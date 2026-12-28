from __future__ import annotations

import hashlib
import hmac
import time

from fastapi import Header, Request

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def internal_service_secret() -> str:
    configured = str(settings.INTERNAL_SERVICE_SECRET or "")
    environment = str(settings.APP_ENV or "production").strip().lower()
    if configured:
        return configured
    if environment in {"development", "test"}:
        return str(settings.JWT_SECRET or "")
    return ""


def build_internal_signature(
    *, secret: str, timestamp: str, method: str, path: str, body: bytes
) -> str:
    body_digest = hashlib.sha256(body).hexdigest()
    message = f"{timestamp}\n{method.upper()}\n{path}\n{body_digest}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


async def require_internal_service(
    request: Request,
    x_hidata_service: str = Header(default=""),
    x_hidata_timestamp: str = Header(default=""),
    x_hidata_signature: str = Header(default=""),
) -> str:
    secret = internal_service_secret()
    if len(secret.encode("utf-8")) < 32:
        raise BusinessException(
            "Internal service authentication is not configured", status_code=503
        )

    allowed_callers = {
        item.strip()
        for item in str(settings.INTERNAL_SERVICE_ALLOWED_CALLERS or "").split(",")
        if item.strip()
    }
    caller = x_hidata_service.strip()
    if caller not in allowed_callers:
        raise BusinessException(
            "Internal service caller is not allowed", status_code=401
        )

    try:
        timestamp = int(x_hidata_timestamp)
    except ValueError as exc:
        raise BusinessException(
            "Invalid internal request timestamp", status_code=401
        ) from exc

    max_skew = max(30, int(settings.INTERNAL_SERVICE_MAX_SKEW_SECONDS))
    if abs(int(time.time()) - timestamp) > max_skew:
        raise BusinessException("Internal request timestamp expired", status_code=401)

    body = await request.body()
    expected = build_internal_signature(
        secret=secret,
        timestamp=x_hidata_timestamp,
        method=request.method,
        path=request.url.path,
        body=body,
    )
    if not hmac.compare_digest(x_hidata_signature, expected):
        raise BusinessException("Invalid internal request signature", status_code=401)
    return caller
