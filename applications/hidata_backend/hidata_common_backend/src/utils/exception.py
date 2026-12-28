from __future__ import annotations

import logging
import re

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    error_response,
)
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    current_request_id,
)

logger = logging.getLogger("hidata.common.exception")


def public_exception_message(request: Request, message: str, status: int) -> str:
    path = request.url.path
    generation = 'generation' in path or path.startswith('/hidata_backend_ai/')
    provider_details = re.search(
        r'供应商|服务商|fullcup|jinchuan|rayix|raysix|wavespeed|xiaojuzi|小橘子|api易|火山方舟|火山引擎|azure|openai|oasis|tencent|token6688',
        message, re.IGNORECASE,
    )
    if not path.startswith(('/api/admin/', '/hidata_manage_backend/')) and (
        provider_details or generation and status >= 500
    ):
        return '当前算力紧张，请稍后重试。'
    return message


class BusinessException(Exception):
    """可预期的业务异常。"""

    def __init__(self, message: str, status_code: int = 400, code: int | None = None):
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


async def business_exception_handler(request: Request, exc: BusinessException):
    """处理业务异常。"""
    logger.warning(
        "business_exception",
        extra=_request_extra(
            request,
            status_code=exc.status_code,
            detail=exc.message,
            error_code=exc.code,
        ),
    )
    response_data = error_response(message=public_exception_message(request, exc.message, exc.status_code), code=exc.code)
    return JSONResponse(
        status_code=exc.status_code,
        headers={"Retry-After": str(exc.retry_after)} if hasattr(exc, "retry_after") else None,
        content=response_data.model_dump(mode="json"),
    )


async def http_exception_handler(request: Request, exc: HTTPException):
    """处理 FastAPI HTTP 异常，例如 JWT 认证失败。"""
    message = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
    logger.warning(
        "http_exception",
        extra=_request_extra(
            request,
            status_code=exc.status_code,
            detail=message,
        ),
    )
    response_data = error_response(message=public_exception_message(request, message, exc.status_code), code=exc.status_code)
    return JSONResponse(
        status_code=exc.status_code,
        content=response_data.model_dump(mode="json"),
        headers=exc.headers,
    )


async def request_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    """将 FastAPI/Pydantic 参数校验错误转换为统一响应。"""
    errors = exc.errors()
    # Validation failures may contain passwords or a signed media query.
    sensitive = request.url.path.startswith(("/api/auth/", "/api/upload/provider-input/"))
    detail = [error.get("type") for error in errors] if sensitive else errors
    logger.warning(
        "request_validation_failed",
        extra=_request_extra(
            request,
            status_code=422,
            detail=detail,
        ),
    )

    field_labels = {
        "account": "账号",
        "password": "密码",
        "email": "邮箱",
        "username": "用户名",
        "code": "验证码",
    }
    first_error = errors[0] if errors else {}
    location = first_error.get("loc") or ()
    field = str(location[-1]) if location else ""
    field_label = field_labels.get(field, field)
    error_type = str(first_error.get("type") or "")
    context = first_error.get("ctx") or {}

    if error_type == "missing":
        message = f"请填写{field_label}" if field_label else "请完整填写请求信息"
    elif error_type == "string_too_short":
        minimum = context.get("min_length")
        message = (
            f"{field_label}至少需要 {minimum} 个字符"
            if field_label and minimum is not None
            else "输入内容长度不足"
        )
    elif error_type == "string_too_long":
        maximum = context.get("max_length")
        message = (
            f"{field_label}不能超过 {maximum} 个字符"
            if field_label and maximum is not None
            else "输入内容过长"
        )
    else:
        message = f"{field_label}格式不正确" if field_label else "请求参数不符合要求"

    response_data = error_response(message=message, code=422)
    return JSONResponse(
        status_code=422,
        content=response_data.model_dump(mode="json"),
    )


async def global_exception_handler(request: Request, exc: Exception):
    """处理未预期的系统异常。"""
    logger.exception(
        "unhandled_exception",
        extra=_request_extra(request, status_code=500),
        exc_info=exc,
    )
    response_data = error_response(message=public_exception_message(request, "服务器内部错误", 500), code=500)
    return JSONResponse(status_code=500, content=response_data.model_dump(mode="json"))
