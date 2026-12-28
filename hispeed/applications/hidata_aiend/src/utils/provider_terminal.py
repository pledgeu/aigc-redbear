from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from applications.hidata_aiend.src.utils.exception import BusinessException


def _read(value: Any, key: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _text(value: Any, limit: int) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()[:limit]


def provider_failure_fields(payload: Any) -> tuple[str, str, str]:
    """Extract bounded, user-safe diagnostics from a provider task response."""
    error = _read(payload, "error")
    sources = [error, payload]

    code = ""
    message = ""
    request_id = ""
    for source in sources:
        if source is None:
            continue
        if not message and isinstance(source, str):
            message = _text(source, 1000)
        if not code:
            for key in ("code", "error_code", "status_code"):
                code = _text(_read(source, key), 200)
                if code:
                    break
        if not message:
            for key in (
                "message",
                "error_message",
                "detail",
                "reason",
                "fail_reason",
                "failure_reason",
                "task_status_msg",
                "status_message",
            ):
                message = _text(_read(source, key), 1000)
                if message:
                    break
        if not request_id:
            for key in ("request_id", "requestId", "trace_id", "traceId"):
                request_id = _text(_read(source, key), 500)
                if request_id:
                    break
    return code, message, request_id


def terminal_provider_error(
    *,
    provider_task_id: str,
    provider_status: str,
    provider_error_code: str = "",
    provider_error_message: str = "",
    provider_request_id: str = "",
) -> dict[str, Any]:
    """Build the evidence required to stop polling one durable provider task."""
    details: dict[str, Any] = {
        "phase": "provider_terminal",
        "terminal": True,
        # The backend intentionally accepts only this canonical terminal value.
        "provider_status": "failed",
        "provider_reported_status": _text(provider_status, 100).lower(),
        "provider_task_id": _text(provider_task_id, 500),
        "provider_error_code": _text(provider_error_code, 200),
        "provider_error_message": _text(provider_error_message, 1000),
    }
    request_id = _text(provider_request_id, 500)
    if request_id:
        details["provider_request_id"] = request_id
    return details


def terminal_provider_result_exception(
    *,
    provider_task_id: str,
    provider_status: str,
    message: str,
    provider_request_id: str = "",
) -> BusinessException:
    """Stop polling when a completed task has no persistable provider result."""
    clean_message = _text(message, 1000) or "供应商任务已结束但未返回有效结果"
    return BusinessException(
        clean_message,
        424,
        provider_error=terminal_provider_error(
            provider_task_id=provider_task_id,
            provider_status=provider_status,
            provider_error_code="INVALID_PROVIDER_OUTPUT",
            provider_error_message=clean_message,
            provider_request_id=provider_request_id,
        ),
    )
