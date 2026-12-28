import json
import logging
import re
import time
from urllib.parse import urlsplit

import requests
from fastapi import HTTPException

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.project_review_schema import (
    ProjectReviewReadRequest,
)
from applications.hidata_backend.hidata_common_backend.src.utils.project_review_auth import (
    CALLER,
    review_secret,
    review_signature,
)

logger = logging.getLogger("hidata.project_review")
REVIEW_ROLE = "project_viewer"
PATH = "/internal/project-review/read"
SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "api_key",
    "apikey",
    "secret",
    "access_token",
    "refresh_token",
    "authorization",
    "credentials",
    "private_key",
}


def redact_review_value(value, owner_id: int | None = None):
    if isinstance(value, dict):
        return {
            key: redact_review_value(item, owner_id)
            for key, item in value.items()
            if str(key).lower() not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [redact_review_value(item, owner_id) for item in value]
    if owner_id and isinstance(value, str):
        match = re.fullmatch(r"/api/upload/content/(\d+)(?:\?thumbnail=true)?", value)
        if match:
            return f"/api/project-review/users/{owner_id}/media/{match[1]}"
    return value


def require_review_role(user):
    if user is None or user.status != 1 or user.role != REVIEW_ROLE:
        raise HTTPException(403, "需要专用项目只读审阅权限")


def read_review_projects(
    category: str, request: ProjectReviewReadRequest, reviewer_id: int
):
    if category != "canvas":
        raise HTTPException(422, "未知项目分类")
    base_url = str(settings.HIDATA_CANVAS_BACKEND_SERVICE_URL or "").rstrip("/")
    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(503, "项目服务地址尚未正确配置")
    body = json.dumps(
        request.model_dump(), separators=(",", ":"), sort_keys=True
    ).encode()
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Hidata-Service": CALLER,
        "X-Hidata-Timestamp": timestamp,
        "X-Hidata-Signature": review_signature(review_secret(), timestamp, PATH, body),
    }
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.post(
                base_url + PATH,
                data=body,
                headers=headers,
                timeout=(5, 20),
                stream=True,
            ) as response:
                chunks, count = [], 0
                for chunk in response.iter_content(65536):
                    count += len(chunk)
                    if count > 10 * 1024 * 1024:
                        raise HTTPException(502, "项目审阅结果过大，请缩小查询范围")
                    chunks.append(chunk)
                data = json.loads(b"".join(chunks))
                if response.status_code == 404:
                    raise HTTPException(404, "项目不存在或不属于所选用户")
                if (
                    not response.ok
                    or not isinstance(data, dict)
                    or data.get("code") != 200
                ):
                    raise HTTPException(502, "项目审阅服务不可用，请检查对应服务配置")
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(502, "项目审阅服务暂不可用") from exc
    logger.info(
        "reviewer=%s owner=%s category=%s project=%s",
        reviewer_id,
        request.owner_id,
        category,
        request.project_id or "list",
    )
    return redact_review_value(data["data"], request.owner_id)
