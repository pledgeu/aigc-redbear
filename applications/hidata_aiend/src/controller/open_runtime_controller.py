"""Token6688 catalog/runtime envelope; no customer-selected URL or credential."""
import json
import re
import time
from decimal import DecimalException, ROUND_CEILING, localcontext

from pydantic import Field
from fastapi import Form, UploadFile, File

from .open_media_controller import router, ProbeRequest, _request
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_backend.shared.providers.token6688 import amount, Token6688Error
from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot


class EstimateRequest(ProbeRequest):
    payload: dict = Field(default_factory=dict)


@router.post("/upload")
def upload(connection: str = Form(...), file: UploadFile = File(...)):
    try:
        conn = MediaConnectionSnapshot.model_validate_json(connection)
    except ValueError:
        raise BusinessException("素材供应商连接无效", 422) from None
    if conn.protocol != "token6688_runtime_v1":
        raise BusinessException("此连接不支持素材上传", 422)
    file.file.seek(0, 2)
    size = file.file.tell()
    file.file.seek(0)
    if not 0 < size <= 50 * 1024 * 1024:
        raise BusinessException("供应商文件上传限制为 50 MiB", 413)
    result = _request(conn, "POST", "/v1/files", files={"file": (file.filename, file.file, file.content_type)})
    from urllib.parse import urlsplit
    parsed = urlsplit(result.get("url", ""))
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in {443, None}:
        raise BusinessException("供应商尚未返回可用素材地址", 503)
    return success_response(data={"url": result["url"], "id": result.get("id")})


@router.post("/catalog")
def catalog(request: ProbeRequest):
    conn = request.connection
    models = _request(conn, "GET", "/v1/models")
    logical = _request(conn, "GET", "/v1/logical-models")
    cards = _request(conn, "GET", "/v1/skills/models")
    pricing = _request(conn, "GET", "/v1/skills/pricing?status=active")
    envelopes = ((models, "data"), (logical, "models"), (cards, "models"), (pricing, "models"))
    if any(not isinstance(body, dict) or not isinstance(body.get(field), list) for body, field in envelopes):
        raise BusinessException("供应商目录格式无效", 503)
    def is_complete(body, field):
        pagination = body.get("pagination")
        for metadata in (body, pagination if isinstance(pagination, dict) else {}):
            if (metadata.get("has_more") or metadata.get("next_cursor") or metadata.get("next_page")
                    or metadata.get("partial") is True or metadata.get("complete") is False):
                return False
            for name in ("total", "total_count"):
                if type(metadata.get(name)) is int and metadata[name] > len(body[field]):
                    return False
        return True
    complete = all(is_complete(body, field) for body, field in envelopes)
    # Some legacy chat/search aliases remain callable although their capability
    # and tariff cards return 404. Require both free routing and live pricing
    # before exposing the documented standard chat contract for such an alias.
    known_cards = {card["name"] for card in cards["models"]}
    known_prices = {price["name"] for price in pricing["models"]}
    for model in models["data"]:
        name = model.get("id")
        if (name in known_cards and name in known_prices) or model.get("category", model.get("type")) != "chat":
            continue
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", name):
            continue
        try:
            checked = _request(conn, "POST", "/api/v1/model-runtime/dry-run", {"model_id": name, "modality": "chat",
                "params": {"messages": [{"role": "user", "content": "hello"}], "max_tokens": 1}, "async": True})
            if checked.get("would_call_vendor") is not False or checked.get("model") != name:
                continue
            quote = _request(conn, "POST", "/v1/pricing-estimate", {"model": name, "modality": "chat",
                "params": {"input_tokens": 100, "output_tokens": 512}, "include_all_channels": True})
            if amount(quote.get("effective_total_rmb", 0)) <= 0:
                continue
        except (BusinessException, ValueError, Token6688Error):
            continue
        if name not in known_cards:
            cards["models"].append({"name": name, "type": "chat", "display_name": name,
                "description": "支持联网搜索的对话模型。" if "search" in name else "对话模型，支持文本生成。",
                "contract_source": "standard_chat_api_verified_dry_run", "param_schema": {}})
        if name not in known_prices:
            pricing["models"].append({"name": name, "type": "chat", "mode": "live_provider_quote"})
    return success_response(data={"models": models["data"], "logical": logical["models"],
        "cards": cards["models"], "pricing": pricing["models"], "complete": complete})


@router.post("/estimate")
def estimate(request: EstimateRequest):
    conn, body = request.connection, request.payload
    if conn.protocol != "token6688_runtime_v1" or body.get("model_id") != conn.upstream_model:
        raise BusinessException("报价模型与连接不符", 422)
    params = dict(body.get("params") or {})
    if conn.catalog["category"] in {"embedding", "rerank"}:
        # These documented synchronous endpoints are absent from pricing-estimate.
        # Fetch this account's live tariff and reserve a conservative token bound.
        tariff = _request(conn, "GET", "/v1/skills/models/" + conn.upstream_model + "/pricing?status=active")
        try:
            channels = tariff["channel_groups"]
            if not isinstance(channels, list) or any(not isinstance(c, dict) for c in channels):
                raise ValueError()
            rates = [amount(c["user_price_per_million_input_rmb"]) for c in channels if c.get("is_active")]
            if not rates or max(rates) <= 0:
                raise ValueError()
            prompt = str(params.get(conn.prompt_field, ""))
            tokens = len(prompt.encode()) + 16
            if conn.catalog["category"] == "rerank":
                tokens = sum(len(str(doc).encode()) + len(prompt.encode()) + 1024 for doc in params.get("documents", []))
            with localcontext() as context:
                context.prec = 28
                context.rounding = ROUND_CEILING
                ceiling = max(rates) * tokens / 1_000_000
        except (KeyError, TypeError, ValueError, Token6688Error, DecimalException):
            raise BusinessException("供应商向量模型原价不可用", 503) from None
        return success_response(data={"required_freeze_rmb": str(ceiling), "max_effective_total_rmb": str(ceiling),
            "effective_total_rmb": str(ceiling), "source": "supplier_live_token_tariff", "estimated_input_tokens": tokens})
    if conn.catalog["category"] == "chat":
        # Reserve a conservative byte-based token ceiling; never price a token
        # model as a flat call. The completed task's paid receipt is authoritative.
        params.update(input_tokens=len(json.dumps(params, ensure_ascii=False).encode()) + 256,
                      output_tokens=params.get("max_tokens", 512))
    result = _request(conn, "POST", "/v1/pricing-estimate", {"model": conn.upstream_model,
        "modality": conn.catalog["category"], "params": params, "include_all_channels": True})
    return success_response(data=result)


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


def _clone(conn, body, call):
    from .open_media_controller import _address, _clients
    import httpx
    params = body["params"]
    if params.get("consent_agreed") is not True or not params.get("consent_statement_version"):
        raise BusinessException("克隆需要声音授权声明", 422, submission_rejected=True)
    target = httpx.URL(params.get("sample_url", ""))
    if target.scheme != "https" or not target.host or target.username or target.password:
        raise BusinessException("音频样本地址无效", 422, submission_rejected=True)
    address = _address(target.host)
    started, raw = time.monotonic(), bytearray()
    with _clients.lease(target.host, address, "private-media-input") as client:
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


def runtime_job(request, call):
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
            accepted = _clone(conn, body, call)
        else:
            accepted = call(conn, "POST", "/api/v1/model-runtime/invoke", body)
        task_id = accepted.get("task_id") or accepted.get("id")
        if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_id):
            raise BusinessException("提交结果待核实，请勿重复请求", 502)
        return success_response(data={"provider_task_id": task_id, "state": "submitted", "poll_after_seconds": 3,
            "provider_state": {"voice_id": accepted.get("id")} if conn.upstream_model == "voice-clone" else {}})
    task_id = request.provider_task_id
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_id): raise BusinessException("任务号无效", 422)
    task = call(conn, "GET", "/v1/tasks/" + task_id)
    if (task.get("task_id") or task.get("id")) != task_id:
        raise BusinessException("供应商任务身份不符", 502)
    if task.get("is_final") is not True:
        return success_response(data={"provider_task_id": task_id, "state": "processing", "poll_after_seconds": 5})
    if task.get("status") in {"failed", "cancelled", "canceled", "timeout", "deleted"}:
        raise BusinessException("供应商模型执行失败", 422)
    if task.get("status") != "completed" or task.get("error"):
        raise BusinessException("供应商任务终态尚无法确认", 502)
    if task.get("cdn_pending"): raise BusinessException("供应商结果转存中", 502)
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
