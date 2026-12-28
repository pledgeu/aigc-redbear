"""Domestic Seedance 2.5 transport. Never send this credential to another origin."""
import hashlib
import json
import logging
import re
from decimal import Decimal
from urllib.parse import quote, urlsplit

import httpx

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import (
    PRE_SEND_ERRORS,
    has_submission_identity,
    video_request_timeout,
)
from applications.hidata_aiend.src.utils.provider_terminal import (
    provider_failure_fields,
)
from applications.hidata_backend.shared.providers.dreamkey import (
    EMPTY_PROMPT,
    MODEL_ID,
    NATIVE_FIELDS,
    OPTION_FIELDS,
    PARAMETERS,
    SUBMIT_DEFAULTS,
    receipt_ratio,
)

TASKS = "https://open.ospreyai.cn/doubao/api/v3/contents/generations/tasks"
TOKEN_LOG = "https://open.ospreyai.cn/api/log/token"
KEY = "OSPREY_SEEDANCE_25_API_KEY"
logger = logging.getLogger(__name__)
_SUCCESS = {"succeeded", "completed", "success"}
_FAILED = {"failed", "canceled", "cancelled", "expired"}
_ECHO_FIELDS = (
    "resolution", "duration", "ratio", "generate_audio", "seed", "watermark", "return_last_frame",
    "draft", "output_format", "omni_reference_task_type", "service_tier", "execution_expires_after", "priority",
)


def preferred():
    return bool((get_env(KEY) or "").strip()) and (get_env("HISPEED_SEEDANCE_PRIMARY") or "osprey").strip() == "osprey"


class Unavailable(BusinessException):
    """No submission occurred, or an explicit capacity/credentials rejection."""


def _trace_id(reply, name):
    value = reply.headers.get(name, "")
    return value if re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", value) else None


def _digest(text):
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def _parameters(payload):
    """Log only bounded model options. Never copy through arbitrary response strings."""
    fields = {}
    if payload.get("model") == MODEL_ID:
        fields["model"] = MODEL_ID
    for name in _ECHO_FIELDS:
        spec = PARAMETERS[name]
        value = payload.get(name)
        if type(value) is not {"integer": int, "boolean": bool, "string": str}[spec["type"]]:
            continue
        if name == "ratio" and receipt_ratio(value):
            fields[name] = value
            continue
        if "enum" in spec and value not in spec["enum"]:
            continue
        if "minimum" in spec and not spec["minimum"] <= value <= spec["maximum"]:
            continue
        fields[name] = value
    if payload.get("tools") == [{"type": "web_search"}]:
        fields["web_search"] = True
    return fields


def receipt_options(task):
    """Only persist optional switches actually echoed with a valid type and value."""
    fields = _parameters(task)
    return {k: fields[k] for k in ("omni_reference_task_type", "watermark", "return_last_frame") if k in fields}


def _total_tokens(usage):
    value = usage.get("total_tokens") if isinstance(usage, dict) else None
    if isinstance(value, str):
        digits = value.lstrip("0")
        if not re.fullmatch("[0-9]{1,19}", digits):
            return None
        value = int(digits)
    return value if type(value) is int and 0 < value < 2**63 else None


def _evidence(event, task_id, **fields):
    # The production text formatter drops extras. Keep the same bounded evidence
    # accessible via record.getMessage() in both text and JSON configurations.
    fields.update(event=event, channel="osprey", task_sha256=_digest(task_id) if task_id else None)
    logger.info("hs_seedance25 %s", json.dumps(fields, separators=(",", ":"), sort_keys=True))


def _rejection_hints(body):
    # Fixed labels only. Never retain error text, caller data, IDs or credentials.
    code, message, _ = provider_failure_fields(body)
    text = (code + " " + message).lower()
    terms = {
        "draft": ("draft", "草稿", "样片"),
        "resolution": ("4k", "resolution", "分辨率"),
        "access": ("permission", "accessdenied", "forbidden", "unauthorized", "not allowed", "权限", "无权"),
        "not_found": ("notfound", "not found", "not exist", "不存在", "找不到"),
        "expired": ("expired", "过期"),
        "unsupported": ("unsupported", "not support", "不支持"),
        "account": ("account", "user", "owner", "project", "账号", "账户", "用户"),
        "quota": ("quota", "balance", "credit", "额度", "余额"),
        "invalid_parameter": ("invalidparameter", "invalid_parameter", "invalid parameter", "参数"),
        "policy": ("policy", "moderation", "privacy", "safety", "审核"),
    }
    return [key for key, words in terms.items() if any(word in text for word in words)]


def _submission(payload, raw, status, task_id, transport="response", *, rejection=None):
    if not logger.isEnabledFor(logging.INFO):
        return
    content = payload["content"]
    text = next((item["text"] for item in content if item["type"] == "text"), None)
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    hints = {"rejection_hints": _rejection_hints(rejection)} if rejection is not None else {}
    _evidence("submit", task_id, http_status=status, transport=transport, **hints,
              fields=sorted(payload), parameters=_parameters(payload),
              roles=[item.get("role", item["type"]) for item in content],
              body_bytes=len(raw), body_sha256=hashlib.sha256(raw).hexdigest(),
              canonical_sha256=_digest(canonical), prompt_sha256=_digest(text) if text is not None else None)


def _insufficient_hold(message):
    """A failed precharge alone is not proof of insufficient funds."""
    if not isinstance(message, str) or "预扣费额度失败" not in message:
        return False
    match = re.search(
        r"用户剩余额度[:：]\s*¥(-?[0-9]{1,16}(?:\.[0-9]{1,10})?)\s*[,，]\s*"
        r"需要预扣费额度[:：]\s*¥([0-9]{1,16}(?:\.[0-9]{1,10})?)(?![0-9.])", message[:1000])
    return bool(match and Decimal(match[1]) < Decimal(match[2]) and Decimal(match[2]) > 0)


def _hold_refused(rows, request_id):
    # One gateway request can produce multiple error rows. Never infer its
    # cause from an adjacent request, even on the same key and model.
    if not request_id or not isinstance(rows, list):
        return False
    matched = False
    for row in rows:
        if not isinstance(row, dict) or row.get("request_id") != request_id:
            continue
        other = row.get("other")
        if isinstance(other, str):
            try:
                other = json.loads(other)
            except (ValueError, RecursionError):
                return False
        if (row.get("model_name") != MODEL_ID or type(row.get("type")) is not int or row["type"] != 5
                or type(row.get("quota")) is not int or row["quota"] != 0
                or not isinstance(other, dict) or type(other.get("status_code")) is not int or other["status_code"] != 403
                or other.get("request_path") != urlsplit(TASKS).path
                or not _insufficient_hold(row.get("content"))):
            return False
        matched = True
    return matched


def _check_refusal(request_id, key):
    """Read only the vendor's own token log. Missing or delayed evidence is inconclusive."""
    if not request_id:
        return False
    try:
        response = httpx.request("GET", TOKEN_LOG, headers={"Authorization": "Bearer " + key},
                                 timeout=2, trust_env=False, follow_redirects=False)
        if response.status_code != 200 or len(response.content) > 2_000_000:
            return False
        data = response.json()
        return (isinstance(data, dict) and data.get("success") is True
                and _hold_refused(data.get("data"), request_id))
    except (httpx.HTTPError, ValueError, RecursionError):
        return False


def _request(method, task_id=None, *, body=None):
    submit = method == "POST"
    key = (get_env(KEY) or "").strip()
    if not key:
        raise BusinessException("视频通道未配置", 422 if submit else 502, submission_rejected=submit)
    url = TASKS if submit else TASKS + "/" + quote(task_id, safe="")
    details = {"provider_code": "osprey", "phase": "provider_submit" if submit else "provider_poll"}
    headers = {"Authorization": "Bearer " + key}
    raw = None
    if submit:
        # Encode once. The trace describes exactly the bytes handed to HTTPX.
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        headers["Content-Type"] = "application/json"
    try:
        reply = httpx.request(method, url, headers=headers, content=raw,
            timeout=video_request_timeout(method, submit_read=60), trust_env=False, follow_redirects=False)
    except PRE_SEND_ERRORS as exc:
        if submit:
            _submission(body, raw, None, None, "not_sent")
        raise Unavailable("视频通道暂时无法连接", 422 if submit else 502,
            submission_rejected=submit, provider_error=details) from exc
    except httpx.HTTPError as exc:
        if submit:
            _submission(body, raw, None, None, "uncertain")
        raise BusinessException("视频服务响应超时，请核对原任务", 424 if submit else 502,
            provider_error={**details, "submission_uncertain": submit}) from exc

    status = reply.status_code
    if submit:
        logger.info("seedance_submit", extra={
            "body_bytes": len(raw), "body_sha256": hashlib.sha256(raw).hexdigest(),
            "body_fields": sorted(body), "status_code": status,
            "gateway_request_id": _trace_id(reply, "x-oneapi-request-id") if status != 403 else None,
            "http_request_id": _trace_id(reply, "x-request-id") if status != 403 else None,
        })
    outbound = body
    try:
        body = reply.json()
    except ValueError:
        body = None
    # The prefixed endpoint always returns the gateway ID at the top level.
    # Never interpret plain V3's numeric data.id as an accepted gateway job.
    if isinstance(body, dict):
        identifier = body.get("id")
        if isinstance(identifier, str) and identifier.strip() and len(identifier) <= 255 and not any(
                char in identifier for char in "/\\?#\r\n"):
            if submit:
                _submission(outbound, raw, status, identifier)
                return body
            if reply.is_success and identifier == task_id and body.get("task_id", identifier) == identifier:
                return body
    if submit:
        _submission(outbound, raw, status, None, rejection=body)
        if isinstance(body, dict) and status in {400, 401, 402, 403, 404, 422, 429} and not has_submission_identity(body):
            code, message, _ = provider_failure_fields(body)
            details.update(upstream_http_status=status, submission_has_task_id=False)
            quota = (code.lower() in {"insufficient_quota", "insufficient_balance", "insufficient_user_quota"}
                     or any(word in message.lower() for word in ("额度不足", "余额不足", "insufficient quota", "insufficient balance")))
            if any(tag in code.lower() for tag in ("privacy", "face", "portrait", "content", "moderation", "safety")):
                reason = ("INPUT_PRIVACY_POLICY_VIOLATION" if any(tag in code.lower() for tag in ("privacy", "face", "portrait"))
                          else "CONTENT_POLICY_VIOLATION")
                raise BusinessException(f"视频素材未通过审核（错误码：{reason}）", 422,
                    submission_rejected=True, provider_error=details)
            if status == 403 and not quota:
                # The plugin can mask a wallet refusal as permission_denied.
                # Improve the diagnosis without changing failover eligibility.
                trace = _trace_id(reply, "x-oneapi-request-id")
                refused = _insufficient_hold(message) or _check_refusal(trace, key)
                if trace or refused:
                    _evidence("refusal", None, request_sha256=_digest(trace) if trace else None,
                              body_sha256=hashlib.sha256(raw).hexdigest(), insufficient_hold=refused)
                if refused:
                    details["provider_error_code"] = details["error_code"] = "PROVIDER_BALANCE_INSUFFICIENT"
                    raise BusinessException("视频服务额度不足（错误码：PROVIDER_BALANCE_INSUFFICIENT）", 422,
                                            submission_rejected=True, provider_error=details)
                details["provider_error_code"] = details["error_code"] = "GENERATION_ACCESS_DENIED"
                raise BusinessException("视频生成请求被拒绝（错误码：GENERATION_ACCESS_DENIED）", 422,
                                        submission_rejected=True, provider_error=details)
            if status in {401, 402, 429} or quota:
                message = "视频服务暂时不可用"
                if quota or status == 402:
                    details["provider_error_code"] = details["error_code"] = "PROVIDER_BALANCE_INSUFFICIENT"
                    message = "视频服务额度不足（错误码：PROVIDER_BALANCE_INSUFFICIENT）"
                raise Unavailable(message, 422, submission_rejected=True, provider_error=details)
            raise BusinessException("视频参数或素材未通过校验（错误码：InvalidParameter）", 422,
                                    submission_rejected=True, provider_error=details)
    else:
        _evidence("receipt", task_id, status="unconfirmed", http_status=status, mismatches=["identity_or_response"])
    raise BusinessException("视频任务回执无法确认，请核对原单", 424 if submit else 502,
        provider_error={**details, "upstream_http_status": status, "submission_uncertain": submit})


def submit(params, request):
    # Compare the final supplier payload with the original AIEND inputs, not
    # with a second copy of the same (possibly lossy) adapter output.
    options = request.provider_options or {}
    draft_id = options.get("draft_task_id")
    expected = {} if draft_id else dict(SUBMIT_DEFAULTS)
    expected.update({k: getattr(request, k) for k in NATIVE_FIELDS if getattr(request, k) is not None})
    expected.update({k: options[k] for k in OPTION_FIELDS - {"callback_url", "web_search", "draft_task_id"}
                     if k in options})
    if any(item.role in {"first_frame", "last_frame"} for item in request.images):
        expected["ratio"] = "adaptive"
    if options.get("web_search"):
        expected["tools"] = [{"type": "web_search"}]
    body = {**params, "model": MODEL_ID}
    # HiSpeed expands the default even for text and frame jobs. The domestic
    # endpoint rejects the field outside reference mode, including "auto".
    if not request.videos and expected.get("omni_reference_task_type") == "auto":
        expected.pop("omni_reference_task_type")
        if body.get("omni_reference_task_type") == "auto":
            body.pop("omni_reference_task_type")
    content = body.get("content")
    if (not isinstance(content, list) or not content or not all(isinstance(item, dict) for item in content)
            or set(body) != {"model", "content", *expected}
            or any(type(body[k]) is not type(v) or body[k] != v for k, v in expected.items())):
        raise BusinessException("视频提交参数与已确认的规格不一致", 422, submission_rejected=True)
    if draft_id:
        expected_content = [{"type": "draft_task", "draft_task": {"id": draft_id}}]
    else:
        # A count alone cannot catch substituted media, swapped first/last
        # frames, or a reordered sequence of numbered references.
        expected_content = [] if request.prompt == EMPTY_PROMPT else [{"type": "text", "text": request.prompt}]
        expected_content.extend({"type": "image_url", "role": image.role, "image_url": {"url": image.url}}
                                for image in request.images)
        for kind, urls in (("video", request.videos), ("audio", request.audios)):
            field = kind + "_url"
            expected_content.extend({"type": field, "role": "reference_" + kind, field: {"url": url}} for url in urls)
    if content != expected_content:
        raise BusinessException("视频提交内容与已确认的任务不一致", 422, submission_rejected=True)
    return _request("POST", body=body)


def expected_fields(params):
    # Adaptive ratio, auto duration and random seed are resolved during generation.
    expected = {"model": MODEL_ID, "output_format": params.get("output_format", "mp4")}
    for key, auto in (("ratio", "adaptive"), ("duration", -1), ("generate_audio", None), ("seed", -1),
                      ("omni_reference_task_type", "auto")):
        if key in params and params[key] != auto:
            expected[key] = params[key]
    if params.get("return_last_frame"):
        expected["return_last_frame"] = True
    return expected


def poll(task_id, state):
    task = _request("GET", task_id)
    status = str(task.get("status") or "").lower()
    if status in _FAILED:
        _evidence("receipt", task_id, status=status, mismatches=[])
    if status in _SUCCESS:
        content = task.get("content") if isinstance(task.get("content"), dict) else {}
        expected = dict(state.get("expected_fields") or {})
        fields = ["video_url"]
        if expected.pop("return_last_frame", False):
            fields.append("last_frame_url")
        expected.update(model=MODEL_ID, resolution=state["resolution"], draft=state.get("draft", False))
        # The gateway may omit the mode. An explicit, echoed selection must match.
        if task.get("omni_reference_task_type") is None:
            expected.pop("omni_reference_task_type", None)
        # Keep the mandatory fields tied to the frozen contract. Other echoed
        # options are recorded when present, never required for a paid result.
        conflicts = [k for k, v in expected.items() if type(task.get(k)) is not type(v) or task[k] != v]
        conflicts.extend(k for k in fields if not _https(content.get(k)))
        usage = task.get("usage")
        tokens = _total_tokens(usage)
        if tokens is None:
            conflicts.append("total_tokens")
        _evidence("receipt", task_id, status=status, parameters=_parameters(task),
                  mismatches=sorted(k if k in PARAMETERS or k in {"model", "total_tokens", *fields} else "unknown" for k in conflicts),
                  video=_https(content.get("video_url")), last_frame=_https(content.get("last_frame_url")),
                  total_tokens=tokens)
        if conflicts:
            # Incomplete or mismatched paid receipts are reconciled on the original job.
            raise BusinessException("视频规格、成片或用量回执不一致，请核对原单", 502)
        # Settlement consumes the exact integer recorded in the evidence.
        task = {**task, "usage": {**usage, "total_tokens": tokens}}
    return task


def _https(url):
    try:
        parsed = urlsplit(url) if isinstance(url, str) else None
        return bool(parsed and parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password)
    except ValueError:
        return False
