from __future__ import annotations

import logging
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    current_request_id,
)

logger = logging.getLogger("hidata.outbound")


@dataclass
class OutboundTrace:
    status_code: int | None = None
    attempt: int = 1

    def capture_response(self, response: Any) -> None:
        value = getattr(response, "status_code", None)
        self.status_code = value if isinstance(value, int) else None


def traced_headers(headers: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return request headers carrying the active distributed trace identifier."""
    result = dict(headers or {})
    request_id = current_request_id()
    if request_id and request_id != "-":
        result.setdefault("X-Request-ID", request_id)
    return result


@contextmanager
def trace_outbound_request(
    *, method: str, target_service: str, path: str, attempt: int = 1
) -> Iterator[OutboundTrace]:
    started_at = time.perf_counter()
    trace = OutboundTrace(attempt=attempt)
    logger.info(
        "outbound_request_started",
        extra={
            "http_method": method.upper(),
            "target_service": target_service,
            "target_path": path,
            "attempt": attempt,
        },
    )
    try:
        yield trace
    except Exception as exc:
        logger.exception(
            "outbound_request_failed",
            extra={
                "http_method": method.upper(),
                "target_service": target_service,
                "target_path": path,
                "elapsed_ms": round((time.perf_counter() - started_at) * 1000, 2),
                "error_type": type(exc).__name__,
                "status_code": trace.status_code,
                "attempt": trace.attempt,
            },
        )
        raise
    else:
        logger.info(
            "outbound_request_completed",
            extra={
                "http_method": method.upper(),
                "target_service": target_service,
                "target_path": path,
                "elapsed_ms": round((time.perf_counter() - started_at) * 1000, 2),
                "status_code": trace.status_code,
                "attempt": trace.attempt,
            },
        )
