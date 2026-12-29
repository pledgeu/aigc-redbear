"""Real local volume and ASGI handlers. No supplier, OSS or database connections."""
import base64
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from django.utils.timezone import now
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.controller import upload_controller as uploads
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import open_local_storage as local
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aZkAAAAASUVORK5CYII=")


@pytest.fixture
def volume(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_MEDIA_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("APP_MEDIA_PUBLIC_URL", "https://media.example.org")
    monkeypatch.setenv("APP_MEDIA_SIGNING_KEY", "unit-test-" * 5)
    rows = {}

    def register(row):
        row.id, row.created_at = len(rows) + 1, now()
        rows[row.id] = row
        return row

    def find(user_id, file_id):
        row = rows.get(file_id)
        return row if row and row.user_id == user_id and row.status == 1 else None

    monkeypatch.setattr(uploads.FileMapper, "get_user_file_by_id", find)
    monkeypatch.setattr(uploads.FileMapper, "create_file", register)
    monkeypatch.setattr(uploads.FileMapper, "mark_file_uploaded", lambda **kw: 1)
    monkeypatch.setattr(uploads.FileService, "_validate_active_user", lambda uid: User(id=uid))
    app = FastAPI()
    app.include_router(uploads.upload_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.dependency_overrides[uploads.get_current_user_id] = lambda: 8
    with TestClient(app) as client:
        yield client, rows


def test_upload_authorization_thumbnail_and_temporary_reuse(volume):
    client, rows = volume
    response = client.post("/api/upload/reference", files={"file": ("one.png", PNG, "image/png")})
    assert response.status_code == 200
    route = response.json()["data"]["url"]
    assert client.get(route).content == PNG
    assert client.get(route + "?thumbnail=true").headers["content-type"] == "image/webp"
    assert rows[1].storage_type == "local" and rows[1].public_url is None

    ref = SimpleNamespace(role="reference_image", ark_portrait_asset_id=None)
    item, = GenerateService._build_input_file_snapshots([(ref, rows[1])])
    assert item["app_local"] and item["private_open_object_key"] == rows[1].storage_path
    ticket = item["public_url"]
    item["public_url"] = None
    task = SimpleNamespace(user_id=8, input_files=[item])
    assert GenerateService._with_fresh_input_urls(task).input_files[0]["public_url"]
    assert item["public_url"] is None

    client.app.dependency_overrides[uploads.get_current_user_id] = lambda: 9
    assert client.get(route).status_code == 404

    def anonymous():
        raise HTTPException(401)

    client.app.dependency_overrides[uploads.get_current_user_id] = anonymous
    assert client.get(route).status_code == 401
    assert client.get(ticket).content == PNG
    assert int(client.head(ticket).headers["content-length"]) == len(PNG)
    assert client.get(ticket.replace("/1?", "/2?")).status_code == 404
    assert client.get(ticket + "x").status_code == 404
    with patch("django.core.signing.time.time", return_value=now().timestamp() + 601):
        assert client.get(ticket).status_code == 404
    rows[1].status = 3
    assert client.get(ticket).status_code == 404


@pytest.mark.parametrize(("kind", "mime", "suffix", "raw"), [
    ("image", "image/png", ".png", PNG), ("video", "video/mp4", ".mp4", b"sample-video"),
])
def test_transfer_generated_media_and_read_owned_range(volume, monkeypatch, kind, mime, suffix, raw):
    client, rows = volume
    addresses = ["2001:db8::1", "203.0.113.2", "203.0.113.3"]
    monkeypatch.setattr(local, "public_addresses", lambda host: addresses)
    attempts = []

    def request(req):
        assert req.headers["Host"] == req.extensions["sni_hostname"] == "output.example.org"
        attempts.append(req.url.host)
        if req.url.host != "203.0.113.3":
            raise httpx.ConnectError("Network unreachable")
        return httpx.Response(200, headers={"Content-Type": mime}, content=raw)

    transport = httpx.MockTransport(request)
    original = httpx.Client
    monkeypatch.setattr(local.httpx, "Client", lambda **kw: original(**kw, transport=transport))
    task = SimpleNamespace(user_id=8, id=4, task_id="GT4")
    row = GenerateService._create_generated_file(task, kind, suffix, source_url="https://output.example.org/file")
    assert attempts == ["203.0.113.2", "203.0.113.3"]
    uploads.FileMapper.create_file(row)
    row.status = 1
    assert row.storage_type == "local" and row.public_url is None
    assert row.metadata["source"] == "ai_generation"
    assert local.owned_path(row).read_bytes() == raw
    url = uploads.FileService.response_url(row)
    assert url == "/api/upload/content/1"
    result = client.get(url, headers={"Range": "bytes=1-4"})
    assert result.status_code == 206 and result.content == raw[1:5]
    local.remove_file(row)
    assert client.get(url).status_code == 404


def test_duration_probe_for_owned_video_with_missing_metadata(volume, monkeypatch):
    client, rows = volume
    row = GenerateService._create_generated_file(SimpleNamespace(user_id=8, id=4, task_id="GT4"),
        "video", ".mp4", base64_content=base64.b64encode(b"sample").decode())
    uploads.FileMapper.create_file(row)
    row.status = 1
    ref = SimpleNamespace(role="reference_video", ark_portrait_asset_id=None)
    with patch("subprocess.run", return_value=SimpleNamespace(stdout=b"3.125")) as probe:
        item, = GenerateService._build_input_file_snapshots([(ref, row)])
        assert item["duration"] == 3.125
        assert probe.call_args.args[0][-1] == str(local.owned_path(row))
        row.metadata["duration"] = 4
        item, = GenerateService._build_input_file_snapshots([(ref, row)])
        assert item["duration"] == 4 and probe.call_count == 1
