"""Submit once to RedBear Hub. Only a verified, task-bound poll can finish a job."""
import re

import httpx

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS
from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
from . import catalog, payloads

DEFAULT_BASE_URL = "https://www.aicrb.com/v1"
_TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,254}")
_REJECTION_CODES = {400, 401, 402, 403, 404, 413, 415, 422, 429}
_FAILURES = {"expired": "任务已过期", "failed": "生成失败", "cancelled": "任务已取消"}


def _rejected(message="RedBear Hub 生成参数、模型或报价无效"):
    return BusinessException(message, 422, submission_rejected=True)


def _unknown():
    return BusinessException("RedBear Hub 提交结果待核实，请勿重复提交", 424,
                             provider_error={"submission_uncertain": True})


def _unverified():
    return BusinessException("RedBear Hub 暂未返回可核实的任务结果，请稍后查询原任务", 502)


def validate_route(reference: str) -> None:
    if (not isinstance(reference, str) or not reference.startswith("redbearhub/")
            or reference.removeprefix("redbearhub/") not in catalog.MODEL_IDS):
        raise _rejected("当前应用尚未启用该模型")


def base_url():
    address = (get_env("REDBEARHUB_BASE_URL") or DEFAULT_BASE_URL).strip().removesuffix("/")
    if address not in (DEFAULT_BASE_URL, "https://hub.redbearai.com"):
        raise BusinessException("REDBEARHUB_BASE_URL 未获授权", 503, submission_rejected=True)
    return address


def _request(path, *, body=None, task_no=None):
    submitting = body is not None
    # /v1 is the catalogue prefix. Native task routes carry their own version.
    base = base_url().removesuffix("/v1")
    headers = {"Authorization": "Bearer " + catalog.api_key()}
    kwargs = {}
    if submitting:
        # Extra correlation only. The upstream contracts do not guarantee POST replay safety.
        headers["Idempotency-Key"] = "app:" + task_no
        kwargs["json"] = body
    try:
        response = httpx.request("POST" if submitting else "GET", base + path, headers=headers,
                                 follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(60 if submitting else 15, connect=5), **kwargs)
    except PRE_SEND_ERRORS:
        if submitting:
            raise _rejected("暂时无法连接 RedBear Hub") from None
        raise _unverified() from None
    except httpx.HTTPError:
        raise (_unknown() if submitting else _unverified()) from None
    if submitting and response.status_code == 404 and not response.content.strip():
        raise _rejected("RedBear Hub 暂未开放该模型接口")
    try:
        data = response.json()
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise (_unknown() if submitting else _unverified())
    if not submitting and not response.is_success:
        raise _unverified()
    return response.status_code, data


def _submit(job, model):
    payload = job.payload
    request = payload.get("request")
    task_no = payload.get("task_no")
    if (not isinstance(task_no, str) or not _TASK_ID.fullmatch(task_no)
            or payload.keys() - {"task_no", "request", "model"} or payload.get("model") not in (None, job.model)
            or not isinstance(request, dict) or request.get("model") != model
            or type(request.get("max_points")) is not int or not 0 <= request["max_points"] < 2**63):
        raise _rejected()
    try:
        path, body = catalog.validate_submission(request)
        if model in ("happywan", "happywan-prime") and base_url() == DEFAULT_BASE_URL:
            # The /v1 gateway also validates legacy video fields before dispatching
            # the native HappyWan payload. Both representations use the same quote.
            params = body["parameters"]
            body.update(prompt=body["input"].get("prompt", ""), duration=params["duration"],
                        metadata={field: params[field] for field in ("resolution", "ratio", "audio")})
        status, data = _request(path, body=body, task_no=task_no)
    except BusinessException as exc:
        if not exc.submission_rejected:
            raise
        raise _rejected(exc.message) from None
    kling = model.startswith("kling-")
    task = data.get("data") if kling else data
    task_id = task.get("id") if isinstance(task, dict) else None
    # Keep an accepted ID even when the gateway returned an error HTTP status.
    if isinstance(task_id, str) and _TASK_ID.fullmatch(task_id):
        if job.family == "text":
            return _chat_result(status, data, task_id, model, request["max_points"])
        return ProviderJobResponse(state="submitted", provider_task_id=task_id,
                                   poll_after_seconds=_delay(model),
                                   provider_state={"max_points": request["max_points"]})
    if task_id is not None or data.get("id") or data.get("task_id"):
        raise _unknown()
    if (status in _REJECTION_CODES or
            (kling and 200 <= status < 300 and type(data.get("code")) is int and data["code"] != 0)):
        message = {401: "密钥无效", 402: "额度不足", 403: "模型未授权", 429: "请求过于频繁"}.get(status, "拒绝了生成请求")
        raise _rejected("RedBear Hub " + message)
    raise _unknown()


def _chat_result(status, data, task_id, model, points):
    """Chat has no polling endpoint. Never infer the answer from hidden reasoning."""
    choices = data.get("choices")
    if (not 200 <= status < 300 or data.get("error") or data.get("model", model) != model
            or data.get("object", "chat.completion") != "chat.completion"
            or not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict)):
        raise _unknown()
    choice = choices[0]
    message = choice.get("message")
    if (choice.get("index", 0) != 0 or not isinstance(message, dict)
            or message.get("role") != "assistant" or not isinstance(message.get("content"), str)
            or not message["content"].strip() or choice.get("finish_reason") not in ("stop", "length")):
        raise _unknown()
    usage = {"charged_points": points}
    reported = data.get("usage")
    if isinstance(reported, dict):
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if type(reported.get(key)) is int and 0 <= reported[key] < 2**63:
                usage[key] = reported[key]
    result = {"provider_name": "redbearhub", "provider_task_id": task_id, "model": model, "usage": usage,
              "content": message["content"], "finish_reason": choice["finish_reason"]}
    return ProviderJobResponse(state="completed", provider_task_id=task_id,
                               provider_state={"max_points": points}, result=result)


def _delay(model):
    return 10 if model == "magi-2" else 2 if model == "kling-image-4.0" else 5


def _media(task, model, family):
    if model.startswith("kling-"):
        outputs = task.get("outputs")
        if not isinstance(outputs, list) or not 1 <= len(outputs) <= (10 if family == "image" else 1):
            raise _unverified()
        items = []
        for output in outputs:
            if not isinstance(output, dict) or output.get("type") != family:
                raise _unverified()
            items.append({"url": payloads.media_url(output.get("url"))})
        return items

    output = task.get("content" if model.startswith("seedance") else "output")
    if not isinstance(output, dict):
        raise _unverified()
    if model == "magi-2":
        return [{"url": payloads.media_url(output.get("kzVideoUrl") or output.get("videoUrl"))}]
    item = {"url": payloads.media_url(output.get("video_url") or output.get("url"))}
    metadata = task.get("metadata") if model.startswith("happy") else output
    if isinstance(metadata, dict) and metadata.get("last_frame_url"):
        item["last_frame_url"] = payloads.media_url(metadata["last_frame_url"])
    return [item]


def _video_usage(task, model):
    """Only forward documented meters from a verified, successful video poll."""
    reported = task.get("usage")
    if not isinstance(reported, dict):
        reported = {}
    if model.startswith("seedance"):
        return {key: reported[key] for key in ("completion_tokens", "total_tokens")
                if type(reported.get(key)) is int and 0 < reported[key] < 2**63}
    if model == "kling-4.5-preview":
        # _media has checked the single video output. Either duration can be a string.
        seconds = {"output_video_duration": task["outputs"][0].get("duration"),
                   "input_video_duration": reported.get("input_duration")}
    elif model.startswith("happy"):
        # usage.duration includes reference footage, which has its own tariff.
        seconds = {key: reported.get(key) for key in ("output_video_duration", "input_video_duration")}
    else:
        return {}

    usage = {}
    for key, value in seconds.items():
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}(?:\.[0-9]{1,15})?", value):
            value = float(value) if "." in value else int(value)
        if type(value) not in (int, float) or not 0 <= value < 2**63:
            continue
        if value == 0 and key == "output_video_duration":
            continue
        if model.startswith("happywan") and value > 45:
            continue
        usage[key] = value
    return usage


def _poll(job, model):
    task_id = job.provider_task_id
    points = job.provider_state.get("max_points")
    if (not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id)
            or type(points) is not int or not 0 <= points < 2**63):
        raise _unverified()
    _, task = _request(payloads.poll_path(model, task_id))
    if model.startswith("kling-"):
        rows = task.get("data")
        if (type(task.get("code")) is not int or task["code"] != 0 or
                not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)):
            raise _unverified()
        task = rows[0]
    if (task.get("id") != task_id
            or task.get("model", payloads.remote_model(model)) not in (model, payloads.remote_model(model))
            or not isinstance(task.get("status"), str)):
        raise _unverified()
    status = task["status"]
    if status in ("queued", "submitted", "in_progress", "processing", "running"):
        return ProviderJobResponse(state="processing", provider_task_id=task_id, poll_after_seconds=_delay(model),
                                   provider_state=job.provider_state)
    if status in _FAILURES:
        # Never copy the upstream error's message, prompt, URLs or other arbitrary fields.
        details = terminal_provider_error(provider_task_id=task_id, provider_status=status)
        raise BusinessException("RedBear Hub " + _FAILURES[status], 422, provider_error=details)
    expected = "completed" if model.startswith("happy") else "succeeded"
    if status != expected or task.get("error"):
        raise _unverified()
    try:
        outputs = _media(task, model, job.family)
    except ValueError:
        raise _unverified() from None
    # Keep the local reservation separate from the supplier's usage meters.
    usage = {"charged_points": points}
    if job.family == "video":
        usage.update(_video_usage(task, model))
    result = {"provider_name": "redbearhub", "provider_task_id": task_id, "model": model,
              "usage": usage,
              job.family + "s": outputs}
    return ProviderJobResponse(state="completed", provider_task_id=task_id,
                               provider_state=job.provider_state, result=result)


def run(job) -> ProviderJobResponse:
    validate_route(job.model)
    model = job.model.removeprefix("redbearhub/")
    family = {"kling-image-4.0": "image", "qwen3.6-flash": "text"}.get(model, "video")
    if job.family != family:
        raise (_unverified() if job.action == "poll" else _rejected())
    if job.action == "submit":
        if job.provider_task_id or job.provider_state:
            raise _unknown()
        return _submit(job, model)
    if job.action == "poll":
        if family == "text":
            # A worker may have checkpointed an ID but lost the synchronous result.
            # No GET exists for this endpoint; never treat that as a terminal rejection.
            raise _unverified()
        return _poll(job, model)
    raise _rejected()
