from __future__ import annotations

import logging
import time
import uuid
from urllib.parse import parse_qsl, urlencode

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from applications.shared.observability.logging_config import (
    reset_request_id,
    set_request_id,
)

logger = logging.getLogger("hidata.request")


def safe_query(query: str) -> str:
    hidden = {"token", "sig", "signature", "access_token", "api_key", "key", "secret"}
    return urlencode([(name, "[redacted]" if name.lower() in hidden else value)
                      for name, value in parse_qsl(query, keep_blank_values=True)])


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        *,
        service_name: str,
        slow_request_ms: int = 1000,
    ) -> None:
        super().__init__(app)
        self.service_name = service_name
        self.slow_request_ms = slow_request_ms

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = set_request_id(request_id)
        started_at = time.perf_counter()
        status_code = 500
        response: Response | None = None
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        except Exception:
            elapsed_ms = self._elapsed_ms(started_at)
            logger.exception(
                "request_unhandled_exception",
                extra=self._log_extra(request, request_id, status_code, elapsed_ms),
            )
            raise
        finally:
            elapsed_ms = self._elapsed_ms(started_at)
            level = logging.INFO
            message = "request_completed"
            if status_code >= 500:
                level = logging.ERROR
                message = "request_failed"
            elif status_code >= 400:
                level = logging.WARNING
                message = "request_rejected"
            elif elapsed_ms >= self.slow_request_ms:
                level = logging.WARNING
                message = "request_slow"

            logger.log(
                level,
                message,
                extra=self._log_extra(request, request_id, status_code, elapsed_ms),
            )
            if response is not None:
                response.headers["X-Request-ID"] = request_id
            reset_request_id(token)

    def _log_extra(
        self,
        request: Request,
        request_id: str,
        status_code: int,
        elapsed_ms: float,
    ) -> dict[str, object]:
        return {
            "service": self.service_name,
            "request_id": request_id,
            "http_method": request.method,
            "path": request.url.path,
            "query": safe_query(str(request.url.query or "")),
            "status_code": status_code,
            "elapsed_ms": round(elapsed_ms, 2),
            "client_ip": request.client.host if request.client else "",
            "user_agent": request.headers.get("user-agent", ""),
        }

    @staticmethod
    def _elapsed_ms(started_at: float) -> float:
        return (time.perf_counter() - started_at) * 1000
