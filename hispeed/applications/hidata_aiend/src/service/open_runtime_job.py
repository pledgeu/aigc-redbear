"""Execute a single runtime step using the media gateway's validated transport."""
import json
import re
import time

from applications.hidata_backend.shared.providers.open_media_protocol import TERMINAL_FAILURE_CODE
from applications.hidata_backend.shared.providers.token6688 import amount, Token6688Error
from ..schema.common_schema import success_response
from ..utils.exception import BusinessException


_MEDIA_FIELDS = ("images", "videos", "audios")


def _reference_counts(body):
    """Keep only counts in the polling checkpoint, never signed input URLs."""
    counts = {}
    if body["modality"] in ("image", "video"):
        params = body.get("params") or {}
        for field in _MEDIA_FIELDS:
            items = params.get(field)
            if field == "images" and body["modality"] == "image":
                # Edits can send the same inputs in both envelope and params.
                items = items or body.get("attachments")
            if isinstance(items, list) and items:
                counts[field] = len(items)
            elif isinstance(items, str) and items:
                counts[field] = 1
    return counts


def _verify_references(task, provider_state, kind):
    """Only compare counters actually reported. Older jobs may have neither side."""
    expected = provider_state.get("reference_counts", {})
    media = task.get("reference_media")
    if media is None:
        media = {}
    if (not isinstance(expected, dict) or not isinstance(media, dict)
            or any(key not in _MEDIA_FIELDS or type(n) is not int or not 1 <= n <= 50
                   for key, n in expected.items())):
        raise BusinessException("供应商参考素材回执尚无法核实", 502)
    if expected and kind == "video" and task.get("request_video_mode") == "text-to-video":
        raise BusinessException("供应商参考素材模式与提交不符", 502)
    for field in _MEDIA_FIELDS:
        entry = media.get(field, {})
        if not isinstance(entry, dict):
            raise BusinessException("供应商参考素材回执尚无法核实", 502)
        counts = [entry[key] for key in ("received", "accepted") if key in entry]
        if field in expected:
            counts.append(expected[field])
        requested = "request_ref_" + field
        if requested in task:
            counts.append(task[requested])
        if any(entry.get(key) for key in ("rejected", "dropped")):
            raise BusinessException("供应商未完整接收参考素材", 502)
        if any(type(n) is not int or not 0 <= n <= 50 or n != counts[0] for n in counts):
            raise BusinessException("供应商参考素材数量尚无法核实", 502)


def _urls(task, field):
    result = task.get("result")
    result = result if isinstance(result, dict) else {}
    entries = result.get(field) or task.get(field)
    if not isinstance(entries, list) or not entries:
        entries = [{"url": task.get("output_url") or task.get("result_url") or result.get("url")}]
    outputs = []
    from urllib.parse import urlsplit
    for entry in entries:
        if isinstance(entry, str): entry = {"url": entry}
        if not isinstance(entry, dict): raise ValueError()
        url = entry.get("url") or entry.get("video_url") or entry.get("audio_url")
        parsed = urlsplit(url) if isinstance(url, str) else None
        if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
        outputs.append({"url": url, **{k: entry[k] for k in ("title", "duration", "format") if k in entry}})
    if not 1 <= len(outputs) <= 50: raise ValueError()
    return outputs


def _clone(conn, body, call, resolve, clients):
    import httpx
    params = body["params"]
    if params.get("consent_agreed") is not True or not params.get("consent_statement_version"):
        raise BusinessException("克隆需要声音授权声明", 422, submission_rejected=True)
    target = httpx.URL(params.get("sample_url", ""))
    if target.scheme != "https" or not target.host or target.username or target.password:
        raise BusinessException("音频样本地址无效", 422, submission_rejected=True)
    address = resolve(target.host)
    started, raw = time.monotonic(), bytearray()
    with clients.lease(target.host, address, "private-media-input") as client:
        with client.stream("GET", target.copy_with(host=address), headers={"Host": target.netloc.decode()},
                           extensions={"sni_hostname": target.host}) as response:
            if response.status_code != 200: raise BusinessException("音频样本暂不可读", 503, submission_rejected=True)
            for chunk in response.iter_bytes():
                if len(raw) + len(chunk) > 20 * 1024 * 1024 or time.monotonic() - started > 20:
                    raise BusinessException("音频样本过大或超时", 422, submission_rejected=True)
                raw.extend(chunk)
    suffix = "wav" if raw[:4] == b"RIFF" else "m4a" if raw[4:8] == b"ftyp" else "mp3"
    return call(conn, "POST", "/v1/audio/voices", files={"file": ("sample." + suffix, bytes(raw), "audio/" + suffix)},
        data={"model": "speech-2.8", "name": params.get("voice_id"),
              "consent_agreed": "true", "consent_statement_version": params["consent_statement_version"]},
        idempotency_key=body["client_request_id"])


def runtime_job(request, call, *, resolve, clients):
    conn = request.connection
    if request.action == "submit":
        body = request.payload
        if (body.get("model_id") != conn.upstream_model or body.get("modality") != conn.catalog["category"]
                or body.get("client_request_id") != request.client_request_id):
            raise BusinessException("运行时模型或任务身份不符", 422, submission_rejected=True)
        if conn.catalog["category"] in {"embedding", "rerank"}:
            params = dict(body["params"])
            prompt = params.pop(conn.prompt_field)
            category = conn.catalog["category"]
            params.update(model=conn.upstream_model)
            params["input" if category == "embedding" else "query"] = prompt
            content = call(conn, "POST", "/v1/embeddings" if category == "embedding" else "/v1/rerank", params,
                           idempotency_key=request.client_request_id)
            try:
                usage = content["usage"]
                if not isinstance(usage, dict) or usage.get("cost_currency") != "CNY":
                    raise ValueError()
                cost = amount(usage["cost_rmb"])
            except (KeyError, TypeError, ValueError, Token6688Error):
                raise BusinessException("供应商同步结果缺少原价实扣回执，请核对任务，勿重复提交", 502) from None
            return success_response(data={"provider_task_id": "sync-" + request.client_request_id, "state": "completed",
                "result": {"provider_name": "open_media_v1", "model": conn.upstream_model,
                    "content": json.dumps(content, ensure_ascii=False),
                    "usage": {"provider_cost_cny": str(cost), "generation_calls": 1},
                    "provider_metadata": {"category": category}}})
        if conn.upstream_model == "voice-clone":
            accepted = _clone(conn, body, call, resolve, clients)
            state = {"voice_id": accepted.get("id")}
        else:
            counts = _reference_counts(body)
            state = {"reference_counts": counts} if counts else {}
            accepted = call(conn, "POST", "/api/v1/model-runtime/invoke", body)
        task_id = accepted.get("task_id") or accepted.get("id")
        if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_id):
            raise BusinessException("提交结果待核实，请勿重复请求", 502)
        return success_response(data={"provider_task_id": task_id, "state": "submitted", "poll_after_seconds": 3,
            "provider_state": state})
    task_id = request.provider_task_id
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_id): raise BusinessException("任务号无效", 422)
    task = call(conn, "GET", "/v1/tasks/" + task_id)
    provenance = task.get("delivery_provenance")
    client_id = getattr(request, "client_request_id", "")
    if ((task.get("task_id") or task.get("id")) != task_id
            or (conn.upstream_model != "voice-clone" and task.get("id") and task["id"] != task_id)
            or (client_id and isinstance(provenance, dict) and provenance.get("client_request_id")
                and provenance["client_request_id"] != client_id)):
        raise BusinessException("供应商任务身份不符", 502)
    if task.get("is_final") is not True:
        return success_response(data={"provider_task_id": task_id, "state": "processing", "poll_after_seconds": 5})
    if task.get("status") in ("failed", "cancelled", "canceled", "timeout", "deleted"):
        if task.get("failure_definitive", True) is not True:
            raise BusinessException("供应商任务终态尚无法确认", 502)
        raise BusinessException("供应商模型执行失败", 422,
                                provider_error={"error_code": TERMINAL_FAILURE_CODE})
    if task.get("status") != "completed" or task.get("error"):
        raise BusinessException("供应商任务终态尚无法确认", 502)
    if task.get("cdn_pending"): raise BusinessException("供应商结果转存中", 502)
    if conn.catalog["kind"] in ("image", "video"):
        _verify_references(task, request.provider_state, conn.catalog["kind"])
    try:
        billing = task.get("billing")
        if not isinstance(billing, dict):
            raise ValueError()
        cost = amount(billing["actual_cost_credits"])
        result = {"provider_name": "open_media_v1", "model": conn.upstream_model, "provider_task_id": task_id,
                  "usage": {"provider_cost_cny": str(cost), "generation_calls": 1},
                  "provider_metadata": {"category": conn.catalog["category"], "channel_id": task.get("channel_id")}}
        kind = conn.catalog["kind"]
        if kind == "text":
            content = task.get("result")
            if conn.upstream_model == "voice-clone":
                voice = task.get("voice_id") or request.provider_state.get("voice_id")
                if not isinstance(voice, str) or not voice.startswith("omfvc_"): raise ValueError()
                content = {"voice_id": voice, "result": content}
            result["content"] = content if isinstance(content, str) else json.dumps(content or {"voice_id": task.get("voice_id")}, ensure_ascii=False)
        else:
            field = {"image": "images", "video": "videos", "audio": "audios"}[kind]
            result[field] = _urls(task, field)
            result["usage"]["output_count"] = len(result[field])
    except (ValueError, TypeError, KeyError, Token6688Error):
        raise BusinessException("结果或供应商实扣回执尚未齐备", 502) from None
    return success_response(data={"provider_task_id": task_id, "state": "completed", "result": result})
