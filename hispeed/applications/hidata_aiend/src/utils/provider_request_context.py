from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar


_platform_task_no: ContextVar[str] = ContextVar(
    "platform_task_no",
    default="",
)
_idempotency_key: ContextVar[str] = ContextVar(
    "provider_idempotency_key",
    default="",
)


@contextmanager
def provider_request_scope(
    platform_task_no: str | None,
    idempotency_key: str | None,
):
    task_token = _platform_task_no.set(
        str(platform_task_no or "").strip()
    )
    idempotency_token = _idempotency_key.set(
        str(idempotency_key or "").strip()
    )
    try:
        yield
    finally:
        _platform_task_no.reset(task_token)
        _idempotency_key.reset(idempotency_token)


def provider_request_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    if _platform_task_no.get():
        headers["X-Platform-Task-No"] = _platform_task_no.get()
    if _idempotency_key.get():
        headers["Idempotency-Key"] = _idempotency_key.get()
    return headers
