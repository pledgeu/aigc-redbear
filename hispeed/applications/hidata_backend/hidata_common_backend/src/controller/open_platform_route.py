"""Uniform public error responses, retry hints and admission timing."""
import logging
from datetime import datetime, timezone

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from .inference_route import InferenceRoute

from ..service import open_platform_service as service
from ..service.open_platform_timing import REQUEST_STARTED_AT
from ..utils.exception import BusinessException
from ..utils.logging_config import current_request_id

logger = logging.getLogger("hidata.common.open_platform")


class PlatformRoute(InferenceRoute):
    """Keep the public error shape stable, including FastAPI dependency validation."""

    def validation_error(self, exc):
        return service.OpenError(422, "invalid_request", "字段缺失或格式无效，请检查请求结构")

    def get_route_handler(self):
        handler = super().get_route_handler()
        paid = self.path.endswith(("/generations", "/contents/generations/tasks", "/chat/completions", "/images/edits"))

        async def handle(request: Request):
            retry_after = 60
            try:
                from ..service.open_inference_edge import check_peer
                await check_peer(request)
                response = await handler(request)
                response.headers["Cache-Control"] = "private, no-store"
                return response
            except service.OpenError as exc:
                error = exc
            except RequestValidationError as exc:
                # A validation exception can contain an entire submitted value.
                error = self.validation_error(exc)
            except (HTTPException, BusinessException) as exc:
                status = exc.status_code
                retry_after = getattr(exc, "retry_after", 60)
                reasons = {
                    400: ("invalid_request", "请求参数不符合模型要求"),
                    401: ("unauthenticated", "身份验证失败"),
                    402: ("insufficient_points", "账户积分不足"),
                    403: ("forbidden", "当前账号没有操作权限"),
                    404: ("not_found", "资源不存在或当前账号无法访问"),
                    409: ("conflict", "请求与当前状态冲突"),
                    413: ("storage_limit", "存储空间或文件大小超出限制"),
                    415: ("unsupported_media_type", "文件格式不受支持或文件内容不符合类型"),
                    422: ("invalid_request", "输入参数不符合模型要求"),
                    429: ("rate_limited", "请求已达到额度限制，请稍后重试"),
                }
                code, message = reasons.get(status, ("service_unavailable", "服务暂不可用"))
                error = service.OpenError(422 if status == 400 else status, code, message, retryable=status >= 500 or status == 429)
            except Exception as exc:
                # Diagnostics must not include raw request bodies, headers, secrets or SQL parameters.
                logger.error("open_platform_request_failed", extra={"exception_type": type(exc).__name__})
                error = service.OpenError(500, "internal_error", "服务暂不可用，请凭请求号联系支持", retryable=True)
            headers = {"Cache-Control": "private, no-store"}
            retryable = error.retryable
            if paid and request.method == "POST" and error.status >= 500 and not request.headers.get("Idempotency-Key"):
                # A failed response does not prove that the admission transaction rolled back.
                headers["x-should-retry"] = "false"
                retryable = False
            if error.status == 401 and request.url.path.startswith(("/api/open/v1/", "/api/v3/contents/generations/")):
                headers["WWW-Authenticate"] = "Bearer"
            if error.status == 429:
                headers["Retry-After"] = str(retry_after)
            return JSONResponse(status_code=error.status, headers=headers, content={"error": {
                "code": error.code, "message": error.message, "retryable": retryable,
                "request_id": current_request_id(),
                **({"details": error.details} if error.details is not None else {}),
            }})

        async def timed_handle(request: Request):
            token = REQUEST_STARTED_AT.set(datetime.now(timezone.utc))
            try:
                return await handle(request)
            finally:
                REQUEST_STARTED_AT.reset(token)

        return timed_handle
