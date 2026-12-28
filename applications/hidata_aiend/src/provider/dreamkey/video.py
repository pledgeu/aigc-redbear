"""DreamKey's asynchronous Ark-compatible video gateway. Never replay a POST."""
from decimal import Decimal, InvalidOperation
import re
import time
from urllib.parse import quote

import httpx

from applications.hidata_backend.shared.providers import dreamkey
from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_5 import HsfzSeedance25
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, unavailable_before_send, video_request_timeout
from applications.hidata_aiend.src.utils.provider_terminal import provider_failure_fields, terminal_provider_error


# Preserve the common backend's terminal input classifications across routes.
_IMAGE_ERROR_CODES = {
    "DREAMKEY_IMAGE_REJECTED": "INPUT_CONTENT_POLICY_VIOLATION",
    "DREAMKEY_IMAGE_RATIO": "INVALID_PARAMETER",
}


def _image_rejection_code(code: str, message: str) -> str | None:
    """Only classify explicit image errors, never infer moderation from HTTP 400."""
    if "参考图触发内容安全拦截" in message or re.search(
        r"\bInputImageSensitiveContentDetected\b", f"{code} {message}", re.IGNORECASE
    ):
        return "DREAMKEY_IMAGE_REJECTED"
    lower = message.lower()
    if ("expected the aspect ratio to be between" in lower and "received image with aspect ratio" in lower
            or re.search(r"\bimage aspect ratio (?:is )?out of range\b", lower)):
        return "DREAMKEY_IMAGE_RATIO"
    return None


class DreamKeyVideo:
    @staticmethod
    def build_params(request, context):
        if context.model_code != dreamkey.CODE:
            raise BusinessException("DreamKey 模型未配置", 400)
        if request.provider_options or request.return_last_frame or request.fps is not None or request.guidance_scale is not None:
            raise BusinessException("DreamKey 当前接入不支持额外Provider参数、fps、guidance_scale或返回尾帧", 400)
        if any(image.url.startswith("asset://") for image in request.images):
            raise BusinessException("DreamKey 参考素材需使用HTTP/HTTPS地址", 400)
        values = {k: getattr(request, k) if getattr(request, k) is not None else v for k, v in dreamkey.DEFAULT_PARAMS.items()}
        if any(image.role in {"first_frame", "last_frame"} for image in request.images):
            values["ratio"] = "adaptive"
        normalized = request.model_copy(update=values)
        HsfzSeedance25._validate_request(normalized, allow_audio_only=True)
        return {"model": context.model_id, "content": HsfzSeedance25._build_content(normalized),
            **values, "watermark": bool(request.watermark),
            **({"seed": request.seed} if request.seed is not None and request.seed >= 0 else {})}

    def _request(self, method, path, **kwargs):
        key = (get_env("DREAMKEY_API_KEY") or "").strip()
        endpoint = (get_env("DREAMKEY_ENDPOINT") or dreamkey.ENDPOINT).strip().rstrip("/")
        if not key:
            raise BusinessException("请配置 DREAMKEY_API_KEY", 422 if method == "POST" else 502)
        evidence = {"provider_code": "dreamkey", "phase": "provider_submit" if method == "POST" else "provider_poll"}
        try:
            response = httpx.request(method, endpoint + path, headers={"Authorization": "Bearer " + key},
                timeout=video_request_timeout(method, submit_read=60), follow_redirects=False, **kwargs)
        except PRE_SEND_ERRORS as exc:
            raise unavailable_before_send(method, "dreamkey", exc) from exc
        except httpx.HTTPError as exc:
            evidence.update(transport_error_type=type(exc).__name__, submission_uncertain=method == "POST")
            raise BusinessException("DreamKey 提交结果不确定，未自动重复提交" if method == "POST" else "DreamKey 任务查询暂时失败",
                424 if method == "POST" else 502, provider_error=evidence) from exc
        evidence["upstream_http_status"] = response.status_code
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected object")
        except ValueError as exc:
            evidence["submission_uncertain"] = method == "POST"
            raise BusinessException("DreamKey 返回无效响应，请核查原任务", 424 if method == "POST" else 502, provider_error=evidence) from exc
        if isinstance(payload.get("data"), dict):
            payload = payload["data"]
        task_id = payload.get("task_id") or payload.get("id")
        evidence["submission_has_task_id"] = bool(task_id)
        # An accepted ID must be checkpointed even when the response is 5xx.
        if method == "POST" and task_id:
            return payload
        if response.status_code >= 300:
            evidence["submission_uncertain"] = method == "POST" and (response.status_code >= 500 or response.status_code == 408)
            code, message, _ = provider_failure_fields(payload)
            if any(word in message.lower() for word in ("积分不足", "余额不足", "insufficient credit", "insufficient balance")):
                code = "PROVIDER_BALANCE_INSUFFICIENT"
            evidence["provider_error_code"] = code
            if method == "POST" and not evidence["submission_uncertain"] and code == "PROVIDER_BALANCE_INSUFFICIENT":
                raise BusinessException("DreamKey 供应商余额不足（错误码：PROVIDER_BALANCE_INSUFFICIENT）", 422, provider_error=evidence)
            if method == "POST" and response.status_code in {400, 422}:
                rejection = _image_rejection_code(code, message)
                if rejection:
                    evidence["provider_error_code"] = rejection
                    evidence["error_code"] = _IMAGE_ERROR_CODES[rejection]
                    raise BusinessException(f"DreamKey 请求失败（错误码：{rejection}）", 422, provider_error=evidence)
            raise BusinessException("DreamKey 请求失败（HTTP %s）" % response.status_code,
                (424 if evidence["submission_uncertain"] else 422) if method == "POST" else 502, provider_error=evidence)
        return payload

    def submit_job(self, request, context):
        params = self.build_params(request, context)
        task = self._request("POST", "/videos/generations", json=params)
        task_id = task.get("task_id") or task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise BusinessException("DreamKey 未返回任务ID，提交结果不确定，未自动重复提交", 424,
                provider_error={"provider_code": "dreamkey", "submission_uncertain": True})
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=5,
            provider_state={"requested_duration": params["duration"], "resolution": params["resolution"]})

    def poll_job(self, provider_task_id, provider_state, context):
        task = self._request("GET", "/videos/tasks/" + quote(str(provider_task_id), safe=""))
        # The gateway retains task_id while replacing id with the underlying
        # Ark task ID after acceptance. Always poll using the gateway identity.
        returned_id = task.get("task_id") or task.get("id")
        if str(returned_id) != str(provider_task_id):
            raise BusinessException("DreamKey 返回的任务ID不匹配", 502)
        status = str(task.get("status") or "").lower()
        if status in {"failed", "canceled", "cancelled", "expired"}:
            code, message, request_id = provider_failure_fields(task)
            rejection = _image_rejection_code(code, message) if status == "failed" else None
            evidence = terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status, provider_error_code=rejection or code,
                provider_error_message="" if rejection else message, provider_request_id=request_id)
            if rejection:
                evidence["error_code"] = _IMAGE_ERROR_CODES[rejection]
                raise BusinessException(f"DreamKey 视频生成失败（错误码：{rejection}）", 422, provider_error=evidence)
            raise BusinessException("DreamKey 视频生成失败", 422, provider_error=evidence)
        if status in {"queued", "pending", "submitted", "running", "processing", "in_progress"}:
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id, poll_after_seconds=5,
                provider_state={**provider_state, "provider_status": status})
        if status not in {"succeeded", "completed", "success"}:
            raise BusinessException("DreamKey 返回未知任务状态", 502)
        content = task.get("content") or {}
        usage = task.get("usage") or {}
        url = content.get("video_url") if isinstance(content, dict) else None
        url = url or task.get("video_url") or task.get("url")
        try:
            tokens = Decimal(str(usage.get("total_tokens")))
            if not tokens.is_finite() or tokens <= 0:
                raise ValueError("Missing token usage")
            result = VideoGenerateResponse(provider_name=context.provider_code, provider_task_id=provider_task_id,
                model=context.model_id, videos=[{"url": url}], usage={"total_tokens": int(tokens)},
                provider_metadata={"model_code": context.model_code, "task_status": status})
        except (ValueError, TypeError, AttributeError, InvalidOperation) as exc:
            # Keep querying the accepted ID if result or billing receipt is not
            # complete. Do not silently settle a successful paid video at zero.
            raise BusinessException("DreamKey 成片或Token用量回执不完整，请查询原任务", 502) from exc
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id,
            provider_state={**provider_state, "provider_status": status}, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 2700
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException("DreamKey 等待超时，请查询原任务", 504)
            time.sleep(job.poll_after_seconds or 5)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return VideoGenerateResponse.model_validate(job.result)


dreamkey_video = DreamKeyVideo()
