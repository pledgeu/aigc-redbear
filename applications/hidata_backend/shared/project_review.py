"""Request and signing contract for cross-service, read-only project review.

This module deliberately imports no application settings or ORM. Each process
loads its own environment; no service inherits another service's database setup.
"""

import hashlib
import hmac
import os
import time

from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

CALLER = "hidata_common_backend"
REVIEW_PATH = "/internal/project-review/read"


class ProjectReviewReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: int = Field(gt=0)
    project_id: str | None = Field(default=None, min_length=1, max_length=100)
    offset: int = Field(default=0, ge=0, le=100_000)
    limit: int = Field(default=30, ge=1, le=100)
    search: str = Field(default="", max_length=100)


def review_signature(secret: str, timestamp: str, path: str, body: bytes) -> str:
    message = f"project-review-v1\n{CALLER}\n{timestamp}\nPOST\n{path}\n{hashlib.sha256(body).hexdigest()}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def review_secret() -> str:
    secret = os.getenv("PROJECT_REVIEW_SERVICE_SECRET", "")
    if len(secret.encode()) < 32:
        raise HTTPException(503, "项目审阅内部鉴权尚未配置")
    return secret


def signed_review_headers(body: bytes) -> dict[str, str]:
    timestamp = str(int(time.time()))
    return {
        "Content-Type": "application/json",
        "X-Hidata-Service": CALLER,
        "X-Hidata-Timestamp": timestamp,
        "X-Hidata-Signature": review_signature(review_secret(), timestamp, REVIEW_PATH, body),
    }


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
