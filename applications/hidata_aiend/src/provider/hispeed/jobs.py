"""Submit immutable HiSpeed quotes and poll by the original task identity."""
from decimal import Decimal
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from applications.hidata_aiend.src.provider.hispeed import client
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error


# Public Seedance errors are a closed set. Never forward supplier text or codes.
_TERMINAL_ERRORS = {
    "InvalidParameter": ("INVALID_PARAMETER", "HiSpeed 生成参数或参考素材组合无效"),
    "CONTENT_POLICY_VIOLATION": ("CONTENT_POLICY_VIOLATION", "提示词或参考素材未通过内容审核"),
    "INPUT_PRIVACY_POLICY_VIOLATION": ("INPUT_PRIVACY_POLICY_VIOLATION", "参考素材未通过隐私审核"),
    "PROVIDER_BALANCE_INSUFFICIENT": ("PROVIDER_BALANCE_INSUFFICIENT", "HiSpeed 额度不足"),
    "GENERATION_ACCESS_DENIED": ("GENERATION_ACCESS_DENIED", "HiSpeed 未授权该生成功能"),
    "TaskExpired": ("TASK_EXPIRED", "HiSpeed 任务已过期"),
}


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = None
    task_no: str = Field(pattern=client.TASK_ID)
    request: client.QuotedGeneration


class _Function(BaseModel):
    name: str = Field(min_length=1)
    arguments: str


class _ToolCall(BaseModel):
    id: str
    type: Literal["function"]
    function: _Function


class _ToolReply(BaseModel):
    tool_calls: list[_ToolCall] = Field(min_length=1, max_length=64)


def _unverified():
    # 502 tells the worker to keep the accepted ID and retry only the GET.
    return BusinessException("HiSpeed 任务回执暂时无法核实，请稍后查询原任务", 502)


def _settled(task: dict) -> bool:
    billing = task.get("billing")
    return billing is None or isinstance(billing, dict) and billing.get("settled") is True


def _tickets(task: dict) -> list[tuple[str, str]]:
    """Use HiSpeed's short-lived same-origin media tickets for streaming to OSS.

    The native output URL needs Bearer authentication. Never give that key to
    the worker, fetch an arbitrary URL, or inline a large video in a DB job.
    """
    task_id = task["task_id"]
    outputs = task.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        raise _unverified()
    receipt = client.request("GET", f"{client.COMPAT}/predictions/{task_id}/result").get("data")
    if (not isinstance(receipt, dict) or receipt.get("id") != task_id
            or receipt.get("model") != "hispeed/" + task["model"] or receipt.get("status") != "completed"
            or receipt.get("error") or not _settled(receipt)
            or receipt.get("reconciliation_required") or receipt.get("reconciliation_manual_required")
            or type(receipt.get("charged_points")) is not int or receipt["charged_points"] != task["charged_points"]
            or not isinstance(receipt.get("outputs"), list)
            or len(receipt["outputs"]) != len(outputs)):
        raise _unverified()
    result = []
    seen = set()
    for item, url in zip(outputs, receipt["outputs"], strict=True):
        if not isinstance(item, dict):
            raise _unverified()
        file_id = item.get("file_id")
        if type(file_id) is not int or not 0 < file_id < 2**63 or file_id in seen:
            raise _unverified()
        seen.add(file_id)
        native = f"/api/open/v1/generations/{task_id}/outputs/{file_id}"
        if item.get("url") not in (native, client.ORIGIN + native):
            raise _unverified()
        # An inner HTTP proxy may reconstruct the public ticket with http://.
        # Only hand the worker a fully validated URL on the fixed HTTPS origin.
        if isinstance(url, str) and url.startswith("http://"):
            url = "https://" + url.removeprefix("http://")
        prefix = f"{client.ORIGIN}{client.COMPAT}/media/{task_id}/{file_id}?token="
        if (not isinstance(url, str) or not url.startswith(prefix)
                or not re.fullmatch(r"[A-Za-z0-9._:%=-]{1,2048}", url[len(prefix):])):
            raise _unverified()
        result.append((item.get("type"), url))
    return result


def _chat_content(task_id: str, message: dict, reason: str) -> str:
    # Never promote reasoning_content or provider extensions to user text.
    for key in ("content", "refusal"):
        value = message.get(key)
        if value is not None and not isinstance(value, str):
            raise _unverified()
        if value and value.strip():
            return value
    if reason == "tool_calls":
        # This application has a text output field. Return the requested calls as data.
        return _ToolReply.model_validate(message).model_dump_json()
    if "content" in message and reason in ("length", "content_filter"):
        # A finished generation cannot produce a different answer on the next GET.
        detail = ("HiSpeed 已达到输出长度限制，未生成正文，请提高最大输出长度"
                  if reason == "length" else "HiSpeed 未返回可展示的正文，请调整提示词")
        raise BusinessException(detail, 424, provider_error={
            "error_code": "INVALID_PROVIDER_OUTPUT", "terminal_output_task_id": task_id,
        })
    raise _unverified()


def _text(task: dict, result: dict) -> None:
    outputs = task.get("text_outputs")
    if not isinstance(outputs, list) or len(outputs) != 1 or not isinstance(outputs[0], dict):
        raise _unverified()
    content = outputs[0].get("content")
    if not isinstance(content, str) or not content.strip():
        raise _unverified()
    # Standard generations may be plain text (including a JSON answer).
    # Published OpenAI-compatible chat tasks contain a task-bound receipt.
    try:
        completion = json.loads(content)
    except (ValueError, RecursionError):
        completion = None
    if isinstance(completion, dict) and completion.get("object") == "chat.completion":
        if completion.get("id") != "chatcmpl-" + task["task_id"]:
            raise _unverified()
        try:
            choice, = completion["choices"]
            message = choice["message"]
            reason = choice["finish_reason"]
            if (choice.get("index", 0) != 0 or message.get("role") != "assistant"
                    or not isinstance(reason, str) or not reason):
                raise _unverified()
            content = _chat_content(task["task_id"], message, reason)
        except (AttributeError, KeyError, TypeError, ValueError):
            raise _unverified() from None
        result["finish_reason"] = reason
        usage = completion.get("usage")
        if isinstance(usage, dict):
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if type(usage.get(key)) is int and usage[key] >= 0:
                    result["usage"][key] = usage[key]
    result["content"] = content


def _result(task: dict, family: str, max_points: int | None) -> dict:
    points = task.get("charged_points")
    if (type(points) is not int or not 0 <= points < 2**63
            or (max_points is not None and points > max_points)
            or not _settled(task)):
        raise _unverified()
    result = {
        "provider_name": "hispeed", "provider_task_id": task["task_id"], "model": task["model"],
        "usage": {"charged_points": points, "provider_cost_cny": str(Decimal(points) / 100)},
    }
    if family == "text":
        _text(task, result)
        return result
    media = []
    for kind, url in _tickets(task):
        if kind == family:
            media.append({"url": url})
        elif family == "video" and kind == "image" and media and "last_frame_url" not in media[-1]:
            media[-1]["last_frame_url"] = url
        else:
            raise _unverified()
    result[family + "s"] = media
    return result


def validate_route(reference: str) -> None:
    provider, _, model = reference.partition("/")
    if provider != "hispeed" or not re.fullmatch(client.PUBLIC_MODEL, model):
        raise BusinessException("当前应用尚未启用该模型服务商或模型", 422, submission_rejected=True)


def run(job) -> ProviderJobResponse:
    model = job.model.removeprefix("hispeed/")
    delay = 5 if job.family == "video" else 2
    if job.action == "submit":
        try:
            submission = Submission.model_validate(job.payload)
        except ValidationError:
            raise BusinessException("HiSpeed 任务缺少有效报价或任务编号", 422, submission_rejected=True) from None
        if submission.request.model != model or submission.model not in (None, job.model):
            raise BusinessException("HiSpeed 报价与提交模型不一致", 422, submission_rejected=True)
        try:
            task = client.request("POST", "/generations", json=submission.request.model_dump(),
                                  idempotency_key="app:" + submission.task_no)
        except BusinessException as exc:
            # The worker reserves non-422 responses for uncertain submissions.
            # An explicit pre-acceptance rejection may release the reservation.
            if not exc.submission_rejected:
                raise
            raise BusinessException(exc.message, 422, submission_rejected=True,
                                    provider_error=exc.provider_error) from None
        return ProviderJobResponse(state="submitted", provider_task_id=task["task_id"], poll_after_seconds=delay,
                                   provider_state={"max_points": submission.request.max_points})

    task_id = job.provider_task_id
    if not re.fullmatch(client.TASK_ID, task_id):
        raise _unverified()
    task = client.request("GET", "/generations/" + task_id)
    if (task.get("task_id") != task_id or task.get("model") != model
            or task.get("task_type") not in {"text_to_" + job.family, "image_to_" + job.family,
                                             "video_to_" + job.family}):
        raise _unverified()
    status = task.get("status")
    if task.get("reconciliation_required") or task.get("reconciliation_manual_required") or status in ("queued", "running"):
        return ProviderJobResponse(state="processing", provider_task_id=task_id, poll_after_seconds=delay,
                                   provider_state=job.provider_state)
    if status in ("failed", "cancelled"):
        error = task.get("error")
        code = error.get("code") if status == "failed" and isinstance(error, dict) else None
        details = terminal_provider_error(provider_task_id=task_id, provider_status=status)
        message = "HiSpeed 任务已取消" if status == "cancelled" else "HiSpeed 生成失败"
        if isinstance(code, str) and code in _TERMINAL_ERRORS:
            details["error_code"], message = _TERMINAL_ERRORS[code]
        raise BusinessException(message, 422, provider_error=details)
    if status != "succeeded" or task.get("error"):
        raise _unverified()
    limit = job.provider_state.get("max_points")
    if limit is not None and type(limit) is not int:
        raise _unverified()
    return ProviderJobResponse(state="completed", provider_task_id=task_id, provider_state=job.provider_state,
                               result=_result(task, job.family, limit))
