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


def test_existing_signed_request_is_accepted_by_canvas(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    from applications.hidata_backend.shared import project_review

    setup_django()
    app = FastAPI()
    lookup = MagicMock()
    from applications.hidata_backend.hidata_canvas_backend.src.controller import project_review_controller as canvas

    app.include_router(canvas.project_review_router)
    monkeypatch.setattr(canvas.CanvasService, "list_user_canvases", lookup)
    lookup.return_value.model_dump.return_value = {"items": [], "total": 0}

    # The signature was generated with the original Common implementation.
    body = b'{"owner_id":12}'
    monkeypatch.setenv("PROJECT_REVIEW_SERVICE_SECRET", "review-isolated-secret-at-least-thirty-two-bytes")
    monkeypatch.setattr(project_review, "time", SimpleNamespace(time=lambda: 1800000000))
    headers = project_review.signed_review_headers(body)
    assert headers["X-Hidata-Signature"] == "752db7f5631f313641936e9562aebc0e3e21b69b5f511a02de07858a243fca12"
    with TestClient(app) as client:
        path = "/internal/project-review/read"
        assert client.post(path, content=b'{"owner_id":13}', headers=headers).status_code == 401
        invalid = b'{"owner_id":12,"limit":101}'
        assert client.post(path, content=invalid, headers=project_review.signed_review_headers(invalid)).status_code == 422
        lookup.assert_not_called()
        result = client.post(path, content=body, headers=headers)
        assert result.status_code == 200
        assert result.json()["data"] == {"items": [], "total": 0}
        lookup.assert_called_once_with(user_id=12, keyword="", offset=0, limit=30)
