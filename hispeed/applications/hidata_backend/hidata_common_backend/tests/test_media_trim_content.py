from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.controller import upload_controller as uploads
from applications.hidata_backend.hidata_common_backend.src.service.media_content_service import stream_media_content, MAX_MEDIA_READ_BYTES
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler


def record(**extra):
    return SimpleNamespace(file_type="video", file_size=6, mime_type="video/mp4", storage_path="users/7/clip.mp4", **extra)


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(uploads.upload_router)
    app.dependency_overrides[uploads.get_current_user_id] = lambda: 7
    app.add_exception_handler(BusinessException, business_exception_handler)
    return TestClient(app)


def test_media_route_rejects_foreign_files_before_storage_read(client, monkeypatch):
    calls = []
    monkeypatch.setattr(uploads.FileMapper, "get_user_file_by_id", lambda **kwargs: calls.append(kwargs))
    response = client.get("/api/upload/media-content", params={"url": "/api/upload/content/99"})
    assert response.status_code == 404
    assert calls == [{"user_id": 7, "file_id": 99}]


@pytest.mark.parametrize("url", ["http://127.0.0.1/private", "https://example.com/video.mp4", "file:///etc/passwd"])
def test_media_route_never_fetches_arbitrary_urls(client, monkeypatch, url):
    monkeypatch.setattr(uploads.FileMapper, "get_user_file_by_id", lambda **_: pytest.fail("unexpected lookup"))
    assert client.get("/api/upload/media-content", params={"url": url}).status_code == 422


def test_media_stream_is_private_bounded_and_closed():
    closed, keys = [], []
    body = SimpleNamespace(iter_bytes=lambda: iter([b"abc", b"def"]), close=lambda: closed.append(True))
    app = FastAPI()
    @app.get("/bytes")
    def read():
        return stream_media_content(record(), lambda key: keys.append(key) or body)
    response = TestClient(app).get("/bytes")
    assert response.content == b"abcdef"
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-length"] == "6"
    assert keys == ["users/7/clip.mp4"]
    assert closed


@pytest.mark.parametrize("chunks", [[b"too-long"], [b"short"]])
def test_media_stream_rejects_truncated_or_oversized_object(chunks):
    closed = []
    body = SimpleNamespace(iter_bytes=lambda: iter(chunks), close=lambda: closed.append(True))
    app = FastAPI()
    @app.get("/bytes")
    def read():
        return stream_media_content(record(), lambda _: body)
    with pytest.raises(ValueError):
        TestClient(app).get("/bytes")
    assert closed


@pytest.mark.parametrize("field,value", [("file_type", "image"), ("file_size", 0), ("file_size", MAX_MEDIA_READ_BYTES + 1)])
def test_invalid_media_rejected_before_open(field, value):
    item = record()
    setattr(item, field, value)
    with pytest.raises(BusinessException):
        stream_media_content(item, lambda _: pytest.fail("unexpected storage request"))


def test_old_browser_content_route_keeps_redirect_contract(client, monkeypatch):
    monkeypatch.setattr(uploads.FileMapper, "get_user_file_by_id", lambda **_: record())
    monkeypatch.setattr(uploads, "_provider_url", lambda _: "https://media.example/clip.mp4")
    response = client.get("/api/upload/content/1", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "https://media.example/clip.mp4"
