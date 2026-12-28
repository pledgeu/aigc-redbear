"""Purpose-bound authentication for cross-service, read-only project review.

This module deliberately imports no application settings or ORM. Each process
loads its own environment; no service inherits another service's database setup.
"""

import hashlib
import hmac
import os
import time

from fastapi import Header, HTTPException, Request

CALLER = "hidata_common_backend"


def review_signature(secret: str, timestamp: str, path: str, body: bytes) -> str:
    message = f"project-review-v1\n{CALLER}\n{timestamp}\nPOST\n{path}\n{hashlib.sha256(body).hexdigest()}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def review_secret() -> str:
    secret = os.getenv("PROJECT_REVIEW_SERVICE_SECRET", "")
    if len(secret.encode()) < 32:
        raise HTTPException(503, "项目审阅内部鉴权尚未配置")
    return secret


async def require_project_review_service(
    request: Request,
    x_hidata_service: str = Header(default=""),
    x_hidata_timestamp: str = Header(default=""),
    x_hidata_signature: str = Header(default=""),
) -> None:
    secret = review_secret()
    try:
        timestamp = int(x_hidata_timestamp)
    except ValueError as exc:
        raise HTTPException(401, "无效审阅签名") from exc
    if x_hidata_service != CALLER or abs(int(time.time()) - timestamp) > 60:
        raise HTTPException(401, "审阅签名过期或调用方无效")
    expected = review_signature(
        secret, x_hidata_timestamp, request.url.path, await request.body()
    )
    if request.method != "POST" or not hmac.compare_digest(
        expected, x_hidata_signature
    ):
        raise HTTPException(401, "无效审阅签名")
