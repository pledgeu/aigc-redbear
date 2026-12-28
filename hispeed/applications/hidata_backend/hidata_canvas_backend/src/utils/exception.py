from __future__ import annotations

import logging

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from applications.hidata_backend.hidata_canvas_backend.src.schema.common_schema import (
    error_response,
)
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    current_request_id,
)

logger = logging.getLogger("hidata.canvas.exception")


class BusinessException(Exception):
    """可预期的业务异常。"""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code if code is not None else status_code


def _request_extra(
    request: Request,
    *,
    status_code: int,
    detail: object | None = None,
    error_code: int | None = None,
) -> dict[str, object]:
    extra: dict[str, object] = {
        "request_id": current_request_id(),
        "status_code": status_code,
        "request_method": request.method,
        "request_path": str(request.url.path),
        "client_ip": request.client.host if request.client else "",
        "user_agent": request.headers.get("user-agent") or "",
    }
    if detail is not None:
        extra["detail"] = detail
    if error_code is not None:
        extra["error_code"] = error_code
    return extra


async def business_exception_handler(
    request: Request,
    exc: BusinessException,
) -> JSONResponse:
    """处理可预期的业务异常。"""
    logger.warning(
        "business_exception",
        extra=_request_extra(
            request,
            status_code=exc.status_code,
            detail=exc.message,
            error_code=exc.code,
        ),
    )
    response_data = error_response(message=exc.message, code=exc.code)
    return JSONResponse(
        status_code=exc.status_code,
        content=response_data.model_dump(mode="json"),
    )


async def http_exception_handler(
    request: Request,
    exc: HTTPException,
) -> JSONResponse:
    """处理 FastAPI HTTP 异常。"""
    message = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
    logger.warning(
        "http_exception",
        extra=_request_extra(request, status_code=exc.status_code, detail=message),
    )
    response_data = error_response(message=message, code=exc.status_code)
    return JSONResponse(
        status_code=exc.status_code,
        content=response_data.model_dump(mode="json"),
        headers=exc.headers,
    )


async def global_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """处理未预期的系统异常。"""
    logger.exception(
        "unhandled_exception",
        extra=_request_extra(request, status_code=500),
        exc_info=exc,
    )
    response_data = error_response(message="服务器内部错误", code=500)
    return JSONResponse(
        status_code=500,
        content=response_data.model_dump(mode="json"),
    )
