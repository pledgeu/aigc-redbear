import asyncio
import json
import time

import pytest
from starlette.requests import Request

from applications.hidata_backend.hidata_common_backend.src.utils.project_review_auth import (
    CALLER,
    require_project_review_service,
    review_signature,
)


def make_request(body, method="POST", path="/internal/project-review/read"):
    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {"type": "http", "method": method, "path": path, "headers": []}, receive
    )


def test_signed_review_binds_owner_body_path_and_caller(monkeypatch):
    secret = "review-isolated-secret-at-least-thirty-two-bytes"
    monkeypatch.setenv("PROJECT_REVIEW_SERVICE_SECRET", secret)
    body = json.dumps({"owner_id": 12}).encode()
    timestamp = str(int(time.time()))
    signature = review_signature(
        secret, timestamp, "/internal/project-review/read", body
    )
    asyncio.run(
        require_project_review_service(make_request(body), CALLER, timestamp, signature)
    )
    for request, caller, stamp, signed in [
        (make_request(b'{"owner_id":13}'), CALLER, timestamp, signature),
        (make_request(body, path="/internal/other"), CALLER, timestamp, signature),
        (make_request(body), "browser", timestamp, signature),
        (make_request(body), CALLER, str(int(timestamp) - 100), signature),
        (make_request(body, method="GET"), CALLER, timestamp, signature),
    ]:
        with pytest.raises(Exception) as caught:
            asyncio.run(require_project_review_service(request, caller, stamp, signed))
        assert caught.value.status_code == 401


def test_missing_secret_fails_closed(monkeypatch):
    monkeypatch.delenv("PROJECT_REVIEW_SERVICE_SECRET", raising=False)
    with pytest.raises(Exception) as caught:
        asyncio.run(
            require_project_review_service(make_request(b"{}"), CALLER, "0", "")
        )
    assert caught.value.status_code == 503
