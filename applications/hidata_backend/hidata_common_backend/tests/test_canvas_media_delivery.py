"""Check Canvas reads and recovery with real routes, disposable SQLite and no OSS traffic."""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import alibabacloud_oss_v2 as oss
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    environment,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.controller import upload_controller as api
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.service import (
    files_service, media_delivery_service as delivery, open_local_storage, upload_recovery_service as recovery,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException, business_exception_handler,
)


def png(color="green"):
    stream = BytesIO()
    Image.new("RGB", (800, 600), color).save(stream, format="PNG")
    return stream.getvalue()


class Body(BytesIO):
    def iter_bytes(self):
        yield self.read()


@pytest.fixture
def media(environment, monkeypatch):  # noqa: F811
    app = FastAPI()
    app.include_router(api.upload_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.dependency_overrides[api.get_current_user_id] = lambda: environment.user.id
    monkeypatch.setattr(api.settings, "ALIYUN_OSS_DOMAIN", "https://assets.example")
    monkeypatch.setattr(api.settings, "ALIYUN_OSS_BUCKET", "fixture")
    monkeypatch.setattr(files_service.file_security_scanner, "scan_stream", lambda _: "clean")
    monkeypatch.setattr(recovery, "ensure_storage_available", Mock())
    monkeypatch.setattr(files_service.oss_util, "upload_prepared_stream", write := Mock())
    monkeypatch.setattr(delivery.oss_client, "get_object", read := Mock())
    monkeypatch.setattr(delivery, "model_input_signer", signer := Mock())
    with TestClient(app) as client:
        def post(body=None, **kwargs):
            return client.post("/api/upload/reference", data={
                "canvas_id": "31", "node_id": "image", "node_type": "image",
                "task_type": "canvas_reference", "upload_recovery_id": "demo-01", **kwargs,
            }, files={"file": ("demo.png", body or png(), "image/png")})
        response = post()
        assert response.status_code == 200, response.text
        file = File.objects.get(pk=response.json()["data"]["file_id"])
        yield SimpleNamespace(
            client=client, post=post, write=write, read=read, signer=signer, file=file,
            url=response.json()["data"]["url"], app=app,
        )


def test_replay_uses_only_confirmed_receipt_and_cannot_move_to_another_node(media, monkeypatch):
    assert media.post().json()["data"]["file_id"] == media.file.pk
    assert media.post(png("red")).status_code == 409
    assert media.post(node_id="different").status_code == 409
    assert media.post(canvas_id="32").status_code == 409
    assert media.post(node_type="video").status_code == 409
    monkeypatch.setattr(recovery, "sleep", lambda _: None)
    File.objects.filter(pk=media.file.pk).update(status=0)
    assert media.post().status_code == 503
    File.objects.filter(pk=media.file.pk).update(status=2)
    assert media.post().status_code == 409
    assert media.write.call_count == File.objects.count() == 1
    recovery.ensure_storage_available.assert_called_once_with(media.file.user_id, len(png()))


@pytest.mark.parametrize("url_kind", ["relative", "oss"])
def test_image_tool_original_and_download_fallback_use_only_owned_source(media, url_kind):
    url = media.url if url_kind == "relative" else media.file.public_url + "?expired=signature"
    media.read.side_effect = lambda _: SimpleNamespace(body=Body(png()))
    for path in ("image-content", "media-content"):
        response = media.client.get(f"/api/upload/{path}", params={"url": url})
        assert response.status_code == 200 and response.content == png()
        assert response.headers["Cache-Control"] == "private, no-store"
        assert response.headers["Content-Type"] == "image/png"
        assert media.read.call_args.args[0].key == media.file.storage_path
    direct = media.client.get("/api/upload/download-url", params={"url": url})
    assert direct.json()["data"]["url"] == media.file.public_url
    assert media.read.call_count == 2


@pytest.mark.parametrize("path", ["thumbnail", "media-content", "image-content", "download-url"])
def test_missing_foreign_and_unmanaged_media_never_reach_storage(media, path):
    media.app.dependency_overrides[api.get_current_user_id] = lambda: media.file.user_id + 1
    for url, status in [
        (media.url, 404), (media.file.public_url, 404),
        ("https://example.invalid/arbitrary.png", 422), ("file:///etc/passwd", 422),
        ("https://[invalid", 422),
    ]:
        result = media.client.get(f"/api/upload/{path}", params={"url": url}, follow_redirects=False)
        assert result.status_code == status
    media.signer.assert_not_called()
    media.read.assert_not_called()


@pytest.mark.parametrize("kind, transform", [
    ("image", "image/resize,m_lfit,w_480,h_480/quality,q_68/format,webp"),
    ("video", "video/snapshot,t_1000,f_jpg,w_480,h_480,m_fast"),
])
def test_both_thumbnail_entrypoints_sign_only_the_requested_derivative(media, kind, transform):
    # Real SDK presigning, explicitly synthetic credentials, no network.
    config = oss.config.load_default()
    config.region = "cn-hangzhou"
    config.credentials_provider = oss.credentials.StaticCredentialsProvider("test-key", "offline")
    media.signer.return_value = oss.Client(config)
    if kind == "video":
        File.objects.filter(pk=media.file.pk).update(file_type=kind, mime_type="video/mp4")
    for path, params in [
        (media.url, {"thumbnail": "true"}),
        ("/api/upload/thumbnail", {"url": media.file.public_url + "?x-oss-process=other"}),
    ]:
        result = media.client.get(path, params={**params, "variant": "canvas"}, follow_redirects=False)
        assert result.status_code == 307
        signed = urlsplit(result.headers["location"])
        assert signed.path == "/" + media.file.storage_path
        assert parse_qs(signed.query)["x-oss-process"] == [transform]
    assert media.client.get(media.url, params={"thumbnail": "true", "variant": "unknown"}).status_code == 422
    media.read.assert_not_called()


def test_local_card_is_smaller_but_original_image_is_intact(media, monkeypatch):
    File.objects.filter(pk=media.file.pk).update(storage_type="local", metadata={"hispeed_local": True})
    monkeypatch.setattr(open_local_storage, "open_object", lambda _: Body(png()))
    card = media.client.get(media.url, params={"thumbnail": "true", "variant": "canvas"})
    assert card.headers["content-type"] == "image/webp"
    assert Image.open(BytesIO(card.content)).size == (480, 360)
    assert len(card.content) < len(png())
    assert media.client.get("/api/upload/image-content", params={"url": media.url}).content == png()
    direct = media.client.get("/api/upload/download-url", params={"url": media.url})
    assert direct.json()["data"] == {"url": None, "delivery": "proxy"}
    media.read.assert_not_called()
    media.signer.assert_not_called()


@pytest.fixture
def private_media(media, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import model_input_signer

    for name, value in {
        "PRIVATE": True, "REGION": "cn-hangzhou", "ACCESS_KEY_ID": "test-key",
        "ACCESS_KEY_SECRET": "offline-only", "PUBLIC_ENDPOINT": "https://media.example.invalid",
        "ENDPOINT": "https://oss-cn-hangzhou-internal.aliyuncs.com",
    }.items():
        monkeypatch.setattr(api.settings, f"ALIYUN_OSS_{name}", value)
    model_input_signer.cache_clear()
    try:
        yield media
    finally:
        model_input_signer.cache_clear()


def test_private_content_redirect_and_download_rebuild_signed_urls_from_owned_keys(private_media):
    media = private_media
    # A stale or malformed stored public URL must never control the signer.
    File.objects.filter(pk=media.file.id).update(public_url="https://other.example.invalid/untrusted")
    response = media.client.get(media.url, follow_redirects=False)
    assert response.status_code == 307 and response.headers["cache-control"] == "private, no-store"
    location = response.headers["location"]
    assert files_service.FileService._build_file_response(media.file).public_url == media.url
    assert files_service.FileService.build_access_url(media.file).startswith("https://media.example.invalid/")
    download = media.client.get("/api/upload/download-url", params={"url": location + "&anything=1"})
    for target in (location, download.json()["data"]["url"]):
        signed = urlsplit(target)
        assert signed.netloc == "media.example.invalid" and signed.path == "/" + media.file.storage_path
        query = parse_qs(signed.query)
        assert query["x-oss-signature"] and 590 <= int(query["x-oss-expires"][0]) <= 600
        assert "anything" not in query
    media.read.assert_not_called()


@pytest.mark.parametrize("bad_path", [
    "hidata_ai/users/999999/images/" + "b" * 32 + ".png",
    "hidata_ai/showcase/snapshots/1/images/" + "b" * 32 + ".png",
    "https://media.example.invalid/hidata_ai/users/1/images/" + "b" * 32 + ".png",
])
def test_private_content_does_not_sign_foreign_or_non_tenant_paths(private_media, monkeypatch, bad_path):
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
    media = private_media
    File.objects.filter(pk=media.file.id).update(storage_path=bad_path)
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", signer := Mock())
    response = media.client.get(media.url, follow_redirects=False)
    assert response.status_code == 404
    signer.assert_not_called()


def test_private_reference_signed_at_quote_and_refreshed_for_worker(private_media, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
    service = generation.GenerateService
    record = private_media.file
    reference = SimpleNamespace(ark_portrait_asset_id=None, role="reference_image")
    snapshots = service._build_input_file_snapshots([(reference, record)])
    quoted = snapshots[0]
    assert "x-oss-signature=" in quoted["public_url"]
    assert quoted["private_open_object_key"] == record.storage_path
    queued = SimpleNamespace(user_id=record.user_id, input_files=[{**quoted, "public_url": None}])
    monkeypatch.setattr(generation, "build_generation_provider_payload", lambda task: task.input_files)
    fresh = service._build_aiend_payload(queued)[0]
    assert "x-oss-signature=" in fresh["public_url"] and queued.input_files[0]["public_url"] is None
    queued.user_id += 1
    with pytest.raises(BusinessException, match="无权访问"):
        service._build_aiend_payload(queued)


@pytest.mark.parametrize("thumbnail", [True, False])
def test_private_admin_preview_signs_original_or_processed_thumbnail(private_media, thumbnail):
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import model_input_signer
    from applications.hidata_backend.hidata_manage_backend.src.controller.logs_controller import task_log_media

    media = private_media
    media.signer.return_value = model_input_signer()
    result = task_log_media.__wrapped__(file_id=media.file.pk, thumbnail=thumbnail, _admin=object())
    signed = urlsplit(result.headers["location"])
    assert result.status_code == 307 and result.headers["cache-control"] == "private, no-store"
    assert signed.netloc == "media.example.invalid" and signed.path == "/" + media.file.storage_path
    assert "x-oss-signature" in signed.query and ("x-oss-process" in signed.query) == thumbnail
