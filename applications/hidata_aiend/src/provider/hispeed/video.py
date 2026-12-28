"""HiSpeed Seedance 2.5 jobs. The extended API includes the actual points charged."""
import re
import time
from decimal import Decimal
from uuid import uuid4

import httpx

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_5 import HsfzSeedance25
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, video_request_timeout
from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
from applications.hidata_backend.shared.providers import hispeed

_TASKS = "/contents/generations/tasks"
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
_TERMINAL_CODES = {
    "InvalidParameter": "INVALID_PARAMETER",
    "INPUT_PRIVACY_POLICY_VIOLATION": "INPUT_PRIVACY_POLICY_VIOLATION",
    "CONTENT_POLICY_VIOLATION": "CONTENT_POLICY_VIOLATION",
    "PROVIDER_BALANCE_INSUFFICIENT": "PROVIDER_BALANCE_INSUFFICIENT",
}


def _rejected(message, code="VIDEO_ROUTE_UNAVAILABLE", status=None):
    details = {"provider_code": "hispeed", "phase": "provider_submit",
               "submission_has_task_id": False, "submission_uncertain": False,
               "error_code": code, "provider_error_code": code}
    if status is not None:
        details["upstream_http_status"] = status
    return BusinessException(message, 422, submission_rejected=True, provider_error=details)


def _uncertain():
    # A gateway 5xx can follow a committed submission. Do not advertise a
    # received failure to the generic failover handler, even without an ID.
    return BusinessException("HiSpeed 提交结果不确定，请核查原任务", 424,
        provider_error={"provider_code": "hispeed", "phase": "provider_submit", "submission_uncertain": True})


def _retry_after(response):
    value = response.headers.get("Retry-After", "")
    return min(60, max(5, int(value))) if re.fullmatch(r"[0-9]{1,4}", value) else 5


def _configuration(submitting=False):
    key = (get_env("HISPEED_API_KEY") or "").strip()
    endpoint = (get_env("HISPEED_ENDPOINT") or hispeed.ENDPOINT).strip().rstrip("/")
    try:
        url = httpx.URL(endpoint)
        valid = (url.scheme == "https" and url.host and not (url.userinfo or url.query or url.fragment)
                 and url.path.endswith("/api/open/v1"))
    except httpx.InvalidURL:
        valid = False
    if not valid or not re.fullmatch(r"[!-~]+", key):
        message = "请配置 HISPEED_API_KEY" if valid else "请将 HISPEED_ENDPOINT 配置为 HTTPS 的 /api/open/v1 地址"
        if submitting:
            raise _rejected(message)
        raise BusinessException(message, 503)
    return endpoint, key


def _output_url(value, task_id):
    """Keep the original ticket intact. The downloader validates DNS and media type."""
    try:
        url = httpx.URL(value) if isinstance(value, str) else None
        if not url or url.scheme != "https" or not url.host or url.userinfo or url.fragment:
            raise ValueError()
        if url.path.startswith("/api/compat/wavespeed/v3/media/"):
            if url.path.split("/")[-2] != task_id or not url.params.get("token"):
                raise ValueError()
    except (ValueError, httpx.InvalidURL):
        raise BusinessException("HiSpeed 成片地址尚未就绪，请查询原任务", 502) from None
    return value


class HiSpeedVideo:
    @staticmethod
    def check_configuration():
        _configuration()

    @staticmethod
    def build_params(request, context):
        if context.provider_code != "hispeed" or context.model_code != hispeed.CODE:
            raise _rejected("HiSpeed 视频模型未配置")
        if request.provider_options.keys() - {"_task_no"}:
            raise BusinessException("HiSpeed 不支持额外的供应商参数", 400)
        if any(image.url.startswith("asset://") for image in request.images):
            raise BusinessException("HiSpeed 参考素材需使用公网 HTTP/HTTPS 地址", 400)
        values = {k: getattr(request, k) if getattr(request, k) is not None else default
                  for k, default in hispeed.DEFAULT_PARAMS.items()}
        if any(image.role in {"first_frame", "last_frame"} for image in request.images):
            values["ratio"] = "adaptive"
        normalized = request.model_copy(update={**values, "provider_options": {}})
        HsfzSeedance25._validate_request(normalized, allow_audio_only=True)
        content = HsfzSeedance25._build_content(normalized)
        if len(content[0]["text"]) > 20000:
            raise BusinessException("HiSpeed 提示词和反向提示词合计最多 20000 字符", 400)
        params = {"model": context.model_id, "content": content, **values, "watermark": bool(request.watermark)}
        for name in ("seed", "return_last_frame"):
            if getattr(request, name) is not None:
                params[name] = getattr(request, name)
        return params

    @staticmethod
    def _request(method, path, *, idempotency_key=None, **kwargs):
        submitting = method == "POST"
        endpoint, key = _configuration(submitting)
        headers = {"Authorization": "Bearer " + key}
        if submitting:
            headers["Idempotency-Key"] = idempotency_key
        try:
            response = httpx.request(method, endpoint + path, headers=headers, follow_redirects=False, trust_env=False,
                                     timeout=video_request_timeout(method, submit_read=120), **kwargs)
        except PRE_SEND_ERRORS:
            if submitting:
                raise _rejected("HiSpeed 视频线路暂不可用") from None
            raise BusinessException("HiSpeed 任务查询暂时失败", 502) from None
        except httpx.HTTPError:
            if submitting:
                raise _uncertain() from None
            raise BusinessException("HiSpeed 任务查询暂时失败", 502) from None
        try:
            body = response.json()
        except ValueError:
            body = None
        status = response.status_code
        if submitting:
            # Checkpoint an accepted job before interpreting any other fields.
            task_id = body.get("id") if isinstance(body, dict) else None
            if isinstance(task_id, str) and _IDENTIFIER.fullmatch(task_id):
                return body, _retry_after(response)
            if task_id or status not in {400, 401, 402, 403, 404, 413, 415, 422, 429}:
                # A 409 may mean the same key already bought a different request.
                raise _uncertain()
            if status == 402:
                raise _rejected("HiSpeed 额度不足（错误码：PROVIDER_BALANCE_INSUFFICIENT）",
                                "PROVIDER_BALANCE_INSUFFICIENT", status)
            if status in {400, 413, 415, 422}:
                raise _rejected("HiSpeed 请求未获受理，请检查参数及参考素材", "GENERATION_REQUEST_REJECTED", status)
            raise _rejected("HiSpeed 视频线路暂不可用", status=status)
        if not response.is_success or not isinstance(body, dict):
            raise BusinessException("HiSpeed 任务查询暂时失败，请稍后查询原任务", 502)
        return body, _retry_after(response)

    def submit_job(self, request, context):
        params = self.build_params(request, context)
        task_no = request.provider_options["_task_no"] if "_task_no" in request.provider_options else uuid4().hex
        if not isinstance(task_no, str) or not _IDENTIFIER.fullmatch(task_no):
            raise BusinessException("HiSpeed 任务编号无效", 400)
        task, delay = self._request("POST", _TASKS, json=params, idempotency_key="hidata:" + task_no)
        return ProviderJobResponse(state="submitted", provider_task_id=task["id"], poll_after_seconds=delay,
            provider_state={"requested_duration": params["duration"], "resolution": params["resolution"]})

    def poll_job(self, provider_task_id, provider_state, context):
        if not isinstance(provider_task_id, str) or not _IDENTIFIER.fullmatch(provider_task_id):
            raise BusinessException("HiSpeed 任务编号无效", 502)
        task, delay = self._request("GET", _TASKS + "/" + provider_task_id)
        if task.get("id") != provider_task_id or task.get("model", context.model_id) != context.model_id:
            raise BusinessException("HiSpeed 返回的任务标识或模型不匹配", 502)
        status = task.get("status")
        reconciling = task.get("reconciliation_required") is True
        if reconciling or status in ("queued", "running"):
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id, poll_after_seconds=delay,
                provider_state={**provider_state, "provider_status": "reconciling" if reconciling else status,
                                "reconciliation_required": reconciling})
        if status in ("failed", "cancelled", "expired"):
            error = task.get("error")
            code = _TERMINAL_CODES.get(str(error.get("code"))) if isinstance(error, dict) else None
            details = terminal_provider_error(provider_task_id=provider_task_id, provider_status=status,
                                              provider_error_code=code or "")
            if code:
                details["error_code"] = code
            raise BusinessException("HiSpeed 视频生成失败" + (f"（错误码：{code}）" if code else ""), 422,
                                    provider_error=details)
        if status != "succeeded" or task.get("error"):
            raise BusinessException("HiSpeed 任务状态暂无法确认", 502)
        points = task.get("charged_points")
        if type(points) is not int or not 0 < points < 2**63:
            raise BusinessException("HiSpeed 实扣积分回执尚未就绪，请查询原任务", 502)
        usage = {"charged_points": points, "provider_cost_cny": str(Decimal(points) / 100)}
        tokens = task["usage"].get("total_tokens") if isinstance(task.get("usage"), dict) else None
        if type(tokens) is int and tokens > 0:
            usage["total_tokens"] = tokens
        content = task.get("content") if isinstance(task.get("content"), dict) else {}
        video = {"url": _output_url(content.get("video_url"), provider_task_id)}
        if content.get("last_frame_url"):
            video["last_frame_url"] = _output_url(content["last_frame_url"], provider_task_id)
        try:
            result = VideoGenerateResponse(provider_name=context.provider_code, provider_task_id=provider_task_id,
                model=context.model_id, videos=[video], usage=usage,
                provider_metadata={"model_code": context.model_code, "task_status": status})
        except ValueError:
            raise BusinessException("HiSpeed 成片地址尚未就绪，请查询原任务", 502) from None
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id,
            provider_state={**provider_state, "provider_status": status, "reconciliation_required": False},
            result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 2700
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException("HiSpeed 等待超时，请查询原任务", 504)
            time.sleep(job.poll_after_seconds or 5)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return VideoGenerateResponse.model_validate(job.result)


hispeed_video = HiSpeedVideo()
