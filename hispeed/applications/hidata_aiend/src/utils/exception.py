from __future__ import annotations

import logging
import re
from typing import Any

from applications.shared.observability.request_logging import route_template
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from applications.hidata_aiend.src.schema.common_schema import error_response
from applications.shared.observability.logging_config import (
    current_request_id,
)

logger = logging.getLogger("hidata.aiend.exception")


class BusinessException(Exception):
    """AIEND predictable business exception."""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: int | None = None,
        *,
        provider_error: dict[str, Any] | None = None,
        submission_rejected: bool = False,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code if code is not None else status_code
        # Internal adapters may retain bounded evidence; never expose credentials in public errors.
        self.provider_error = provider_error or {}
        self.submission_rejected = submission_rejected


def _request_extra(request: Request, status_code: int, **extra: Any) -> dict[str, Any]:
    return {
        "request_id": current_request_id(),
        "http_method": request.method,
        "path": route_template(request.scope),
        "status_code": status_code,
        **extra,
    }


async def business_exception_handler(
    request: Request, exc: BusinessException
) -> JSONResponse:
    logger.warning(
        "aiend_business_exception",
        extra=_request_extra(request, exc.status_code, error_code=exc.code),
    )
    response_data = error_response(message=exc.message, code=exc.code)
    from applications.hidata_aiend.src.utils.provider_availability import (
        failed_submission_response, has_submission_identity,
    )
    if failed_submission_response(exc):
        submitting = request.url.path.endswith(('/jobs/submit', '/generate'))
        if request.url.path == '/internal/provider-jobs':
            try:
                body = await request.json()
            except (ValueError, RuntimeError):
                body = None
            submitting = isinstance(body, dict) and body.get('action') == 'submit'
        if submitting:
            response_data.data = {"failover_allowed": True}
    # Forward a bounded machine code so a generic provider message cannot hide
    # an input/content rejection. Raw provider payloads stay inside AIEND.
    error_code = exc.provider_error.get("error_code")
    if isinstance(error_code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", error_code):
        response_data.data = {**(response_data.data or {}), "error_code": error_code}
    if request.url.path == "/internal/provider-jobs":
        from applications.hidata_backend.shared.providers.native_receipt import terminal_outcome
        identifier = exc.provider_error.get("provider_task_id")
        outcome = terminal_outcome(exc.provider_error, identifier)
        if outcome:
            # Only the trusted adapter's outcome and task identity cross the
            # internal boundary. Do not serialize diagnostics or vendor bodies.
            response_data.data = {"task_outcome": outcome, "provider_task_id": identifier}
    if exc.submission_rejected:
        # Forward only certainty, never raw provider evidence or credentials.
        response_data.data = {**(response_data.data or {}), "submission_rejected": True}
        details = exc.provider_error
        if (exc.status_code == 409 and details.get("provider_code") == "rayix"
                and details.get("phase") == "asset_preparing"
                and details.get("error_code") == "RAYIX_ASSET_NOT_READY"
                and not details.get("provider_task_id")):
            response_data.data["asset_preparing"] = True
    if request.url.path == "/internal/provider-jobs" or request.url.path.endswith("/generate"):
        details = exc.provider_error
        status = details.get("upstream_http_status", details.get("status_code"))
        terminal = (response_data.data or {}).get("task_outcome")
        if not terminal and (has_submission_identity(details) or details.get("submission_uncertain")
                or (type(status) is int and (status in {408, 409, 425} or status >= 500 or 300 <= status < 400))):
            # Some adapters map vendor 5xx messages onto 4xx errors. Preserve
            # provenance even if legacy code also suggests route failover.
            response_data.data = {**(response_data.data or {}), "submission_uncertain": True}
            response_data.data.pop("submission_rejected", None)
        elif (details.get("phase") == "provider_submit" and details.get("submission_has_task_id") is False
              and status in (400, 401, 402, 403, 404, 422, 429) and exc.status_code == 422):
            response_data.data = {**(response_data.data or {}), "submission_rejected": True}
    return JSONResponse(
        status_code=exc.status_code,
        content=response_data.model_dump(mode="json"),
    )


async def request_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [item.get("type") for item in exc.errors()[:8]]
    logger.warning(
        "aiend_request_validation_failed",
        extra=_request_extra(
            request,
            422,
            validation_errors=errors,
        ),
    )
    response_data = error_response(message="请求参数校验失败", code=422)
    if request.url.path == "/internal/provider-jobs":
        response_data.data = {"submission_rejected": True}
    return JSONResponse(status_code=422, content=response_data.model_dump(mode="json"))


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
    logger.warning(
        "aiend_http_exception",
        extra=_request_extra(request, exc.status_code),
    )
    response_data = error_response(message=message, code=exc.status_code)
    return JSONResponse(
        status_code=exc.status_code,
        content=response_data.model_dump(mode="json"),
        headers=exc.headers,
    )


async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("aiend_unhandled_exception", extra=_request_extra(request, 500, error_type=type(exc).__name__))
    response_data = error_response(message="AI生成服务执行失败", code=500)
    return JSONResponse(status_code=500, content=response_data.model_dump(mode="json"))
