"""Correlate requests through the last streamed byte without recording customer content."""
from __future__ import annotations

import logging
import re
import time
import uuid
from urllib.parse import parse_qsl, urlencode

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from applications.shared.observability.logging_config import reset_request_id, set_request_id

logger = logging.getLogger("hidata.request")
CORRELATION_ID = re.compile(r"[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


def safe_query(query: str) -> str:
    """Compatibility helper for diagnostic filters. Access logs omit queries altogether."""
    allowed = {"limit", "offset", "page", "page_size", "model", "status"}
    return urlencode([(name, value) for name, value in parse_qsl(query, keep_blank_values=True)
                      if name in allowed and re.fullmatch(r"[A-Za-z0-9_./-]{1,100}", value)])


def route_template(scope: Scope) -> str:
    # Raw URLs may include private file IDs, signatures or arbitrary unmatched input.
    return getattr(scope.get("route"), "path", None) or "<unmatched>"


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp, *, service_name: str, slow_request_ms: int = 1000) -> None:
        self.app = app
        self.service_name = service_name
        self.slow_request_ms = slow_request_ms

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        supplied = Headers(scope=scope).get("x-request-id", "")
        request_id = supplied if CORRELATION_ID.fullmatch(supplied) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        token = set_request_id(request_id)
        started_at = time.perf_counter()
        status_code = 500
        headers_ms = None
        complete = False
        error_type = None

        async def observe(message: Message) -> None:
            nonlocal status_code, headers_ms, complete
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers_ms = round((time.perf_counter() - started_at) * 1000, 2)
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                complete = True

        try:
            await self.app(scope, receive, observe)
        except BaseException as exc:
            error_type = type(exc).__name__
            raise
        finally:
            reset_request_id(token)
            elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
            if not complete or error_type:
                level, name = logging.WARNING, "request_interrupted"
            elif status_code >= 500:
                level, name = logging.ERROR, "request_failed"
            elif status_code >= 400:
                level, name = logging.WARNING, "request_rejected"
            elif elapsed_ms >= self.slow_request_ms:
                level, name = logging.WARNING, "request_slow"
            else:
                level, name = logging.INFO, "request_completed"
            logger.log(level, name, extra={
                "service": self.service_name, "request_id": request_id,
                "http_method": scope["method"], "path": route_template(scope),
                "status_code": status_code, "elapsed_ms": elapsed_ms, "headers_ms": headers_ms,
                "error_type": error_type,
            })
