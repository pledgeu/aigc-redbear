import base64
from io import BytesIO
from types import SimpleNamespace

import pytest
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper as SQLiteConnection
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.controller import open_platform_controller as api
from applications.hidata_backend.hidata_common_backend.src.middleware.security import SecurityMiddleware
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction, UserPointAccount
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_image_connection_model import OpenImageConnection
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey, OpenApiKeyBudget, OpenApplication, OpenApplicationFile, OpenGeneration, OpenModelPublication, OpenModelPublicationVersion,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import OpenWebhookConfig, OpenWebhookDelivery
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import validate_publication_parameters
from applications.hidata_backend.hidata_common_backend.src.service import membership_points_service, storage_quota_service
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService, redis_util
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import create_access_token


# The repository blocks all external services during pytest. Allow only this particular
# SQLite class to connect, and only to this test's disposable local file.
_connect_sqlite = SQLiteConnection.ensure_connection


@pytest.fixture
def environment(tmp_path, monkeypatch):
    original = connections["default"]
    sqlite_path = str(tmp_path / "platform.sqlite")
    del connections["default"]
    monkeypatch.setitem(connections.settings, "default", {
        **original.settings_dict, "ENGINE": "django.db.backends.sqlite3", "NAME": sqlite_path, "OPTIONS": {},
        "HOST": "", "PORT": "", "USER": "", "PASSWORD": "", "CONN_HEALTH_CHECKS": False,
    })

    def connect_local(db):
        assert db.settings_dict["NAME"] == sqlite_path
        return _connect_sqlite(db)

    monkeypatch.setattr(SQLiteConnection, "ensure_connection", connect_local)
    try:
        with connections["default"].schema_editor() as editor:
            for table in (User, AiProvider, AiModel, SystemConfig, GenerateTask, File, GenerateTaskOutput,
                          UserPointAccount, PointTransaction, OpenImageConnection, OpenMediaConnection, OpenApplication,
                          OpenApiKeyBudget, OpenApiKey, OpenModelPublication, OpenModelPublicationVersion, OpenGeneration, OpenApplicationFile, OpenWebhookConfig, OpenWebhookDelivery):
                editor.create_model(table)
        user = User.objects.create(account="test-owner")
        wallet = UserPointAccount.objects.create(user=user, balance=50)
        provider = AiProvider.objects.create(code="openai_images_v1", name="Test")
        connection = OpenImageConnection.objects.create(label="Fixture", protocol="openai_images_v1",
            base_url="https://images.example.test/v1", upstream_model="fixture", secret_ref="HIDATA_OPEN_IMAGE_KEY_FIXTURE")
        model = AiModel.objects.create(provider=provider, code="openimg-fixture", name="Test", model_type="image",
                                       input_types=["text"], output_types=["image"])
        publication = OpenModelPublication.objects.create(public_id="image-v1", model=model, display_name="Image",
            open_image_connection_id=connection.pk, enabled=True, parameters={"size": {"type": "string", "enum": ["1024x1024"]}},
            defaults={"size": "1024x1024"})
        # Keep quote signing, task creation, freezing, ownership, output reads, rotation and all
        # their database transactions real. Stub pricing/entitlement inputs and external services.
        monkeypatch.setattr(PricingService, "calculate_quote", lambda **_: SimpleNamespace(point=7, pricing_snapshot={'policy': {'point_value_cny': '0.01'}}))
        monkeypatch.setattr(GenerateService, "_validate_generation_entitlement", lambda _: {})
        monkeypatch.setattr(storage_quota_service, "ensure_storage_available", lambda *_: None)
        monkeypatch.setattr(membership_points_service, "sync_account", lambda account: account)
        monkeypatch.setattr(redis_util, "acquire_lock", lambda **_: "lock")
        monkeypatch.setattr(redis_util, "release_lock", lambda **_: True)
        sent = []
        monkeypatch.setattr(GenerateService, "dispatch_task", lambda task_pk: sent.append(task_pk))
        app = FastAPI()
        app.add_middleware(SecurityMiddleware)
        app.include_router(api.public_router)
        app.include_router(api.developer_router)
        with TestClient(app) as client, TestClient(app) as external:
            client.cookies.set("access_token", create_access_token(user.id, user.account))
            client.cookies.set("csrf_token", "csrf-test")
            client.headers["X-CSRF-Token"] = "csrf-test"
            yield SimpleNamespace(client=client, external=external, wallet=wallet, user=user,
                                  model=model, connection=connection, publication=publication, sent=sent)
    finally:
        connections["default"].close()
        connections["default"] = original


def make_app(env, name):
    apps = "/api/developers/applications"
    response = env.client.post(apps, json={"name": name})
    assert response.status_code == 201, response.text
    path = f"{apps}/{response.json()['id']}"
    key = env.client.post(f"{path}/keys", json={"name": "service"})
    assert key.status_code == 201, key.text
    return path, key.json()


def auth(key):
    return {"Authorization": "Bearer " + key["secret"]}


def test_submit_retry_rotate_and_scope(environment, monkeypatch):
    env = environment
    path, key = make_app(env, "first")
    _, other_key = make_app(env, "second")
    public = "/api/open/v1"
    assert "secret" not in env.client.get(f"{path}/keys").json()["items"][0]
    assert OpenApiKey.objects.get(pk=key["id"]).digest != key["secret"]
    assert env.external.get(public + "/models").status_code == 401
    assert env.external.get(public + "/models", headers=auth(key)).json()["items"][0]["id"] == "image-v1"
    headers = {**auth(key), "Idempotency-Key": "same-request"}
    body = {"model": "image-v1", "prompt": "a ceramic cup", "max_points": 8}
    assert env.external.post(public + "/quotes", json=body, headers=headers).json()["quoted_points"] == 7
    response = env.external.post(public + "/generations", json=body, headers=headers)
    assert response.status_code == 202, response.text
    result = response.json()
    status_url = result["status_url"]
    assert result["parameters"] == {"size": "1024x1024"}
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (43, 7)
    route = GenerateTask.objects.get().result_summary["_provider_job"]["route"]
    assert route["open_image_connection_id"] == str(env.connection.id)
    assert "secret_ref" not in str(route)
    assert PointTransaction.objects.count() == len(env.sent) == 1
    rotated = env.client.post(f"{path}/keys/{key['id']}/rotate")
    assert rotated.status_code == 201
    assert env.external.get(status_url, headers=auth(key)).status_code == 401
    later = {**auth(rotated.json()), "Idempotency-Key": "same-request"}
    env.connection.enabled = False
    env.connection.save(update_fields=["enabled"])
    # A saved v1 snapshot from before multi-media publication can be recovered after an upgrade.
    OpenGeneration.objects.update(snapshot={"parameters": result["parameters"]})
    replay = env.external.post(public + "/generations", json={**body, "input_files": []}, headers=later)
    assert replay.json()["task_id"] == result["task_id"] and replay.json()["task_type"] == "text_to_image"
    conflict = env.external.post(public + "/generations", json={**body, "prompt": "different"}, headers=later)
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "idempotency_conflict"
    assert env.external.get(status_url, headers=auth(other_key)).status_code == 404
    assert env.external.get(public + "/generations", headers=auth(other_key)).json()["total"] == 0
    assert OpenGeneration.objects.count() == GenerateTask.objects.count() == PointTransaction.objects.count() == len(env.sent) == 1
    assert env.external.get(public + "/usage", headers=later).json()["request_count"] == 1
    assert env.client.get(path + "/generations").json()["items"][0]["source"] == "api"
    assert env.external.get(public + "/models", headers=later).json()["items"] == []

    task = GenerateTask.objects.get()
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCA"
                           "O+jLoQAAAAASUVORK5CYII=")
    asset = File.objects.create(user=env.user, file_name="test.png", file_type="image", file_size=len(png),
                                storage_path=f"hidata_ai/users/{env.user.pk}/images/{'a' * 32}.png", mime_type="image/png")
    GenerateTaskOutput.objects.create(user=env.user, task=task, file=asset, output_type="image")
    assert env.external.get(f"{status_url}/outputs/{asset.pk}", headers=later).status_code == 404
    task.status = "success"
    task.save(update_fields=["status"])
    assert api.service.get(api.service.authenticate(rotated.json()["secret"]), task.task_id)["outputs"]
    item = env.external.get(status_url, headers=later).json()["outputs"][0]
    assert item["file_id"] == asset.pk
    assert env.external.get(item["url"], headers=auth(other_key)).status_code == 404

    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.service.media_content_service import MAX_OPEN_IMAGE_BYTES
    opened = []

    class ImageBody(BytesIO):
        def iter_bytes(self):
            while chunk := self.read(11):
                yield chunk

    def fetch_object(request):
        assert request.key == asset.storage_path
        body = ImageBody(png)
        opened.append(body)
        return SimpleNamespace(body=body)

    monkeypatch.setattr(oss_client, "get_object", fetch_object)
    download = env.external.get(item["url"], headers=later, follow_redirects=False)
    assert download.status_code == 200 and download.content == png
    assert download.headers["content-type"] == "image/png"
    assert download.headers["cache-control"] == "private, no-store"
    assert download.headers["x-content-type-options"] == "nosniff" and opened[-1].closed
    assert env.client.get(f"{path}/generations/{task.task_id}/outputs/{asset.pk}").content == png
    asset.file_size = MAX_OPEN_IMAGE_BYTES + 1
    asset.save(update_fields=["file_size"])
    assert env.external.get(item["url"], headers=later).status_code == 413
    asset.file_size, asset.mime_type = len(png), "image/svg+xml"
    asset.save(update_fields=["file_size", "mime_type"])
    assert env.external.get(item["url"], headers=later).status_code == 422
    assert len(opened) == 2 and all(stream.closed for stream in opened)
    assert env.client.post(f"{path}/keys/{rotated.json()['id']}/revoke").status_code == 200
    assert env.external.get(public + "/usage", headers=later).status_code == 401


def test_validation_budget_and_transaction_rollback(environment, monkeypatch):
    env = environment
    path, key = make_app(env, "billing")
    create = "/api/open/v1/generations"
    body = {"model": "image-v1", "prompt": "cup"}
    headers = {**auth(key), "Idempotency-Key": "retry-same-key"}
    for changes, status in (({"max_points": 6}, 409), ({"prompt": "p" * 20001}, 422),
                            ({"parameters": {"size": "bad"}}, 422), ({"parameters": {"provider_options": {}}}, 422)):
        assert env.external.post(create, json={**body, **changes}, headers=headers).status_code == status
    assert not OpenGeneration.objects.exists() and not PointTransaction.objects.exists()
    env.wallet.balance = 3
    env.wallet.save()
    response = env.external.post(create, json=body, headers=headers)
    assert response.status_code == 402 and response.json()["error"]["code"] == "insufficient_points"
    assert not OpenGeneration.objects.exists() and not GenerateTask.objects.exists() and not env.sent
    env.wallet.balance = 30
    env.wallet.save()
    accepted = env.client.post(path + "/generations", json=body, headers={"Idempotency-Key": "retry-same-key"})
    assert accepted.status_code == 202 and accepted.json()["source"] == "playground"
    assert PointTransaction.objects.count() == OpenGeneration.objects.count() == 1


def test_public_api_schema_and_publication_parameter_rules(environment):
    env = environment
    spec = env.external.get("/api/open/v1/openapi.json").json()
    assert spec["components"]["securitySchemes"]["ApiKey"]["scheme"] == "bearer"
    assert spec["paths"]["/api/open/v1/generations"]["post"]["security"] == [{"ApiKey": []}]
    assert all(path.startswith("/api/open/v1/") for path in spec["paths"])
    with pytest.raises(ValueError):
        validate_publication_parameters({"base_url": {"type": "string"}}, {})
    with pytest.raises(ValueError):
        validate_publication_parameters({"seed": {"type": "integer", "minimum": 1}}, {"seed": False})


def publish(model, public_id, task_type, parameters=None, defaults=None):
    return OpenModelPublication.objects.create(
        model=model, public_id=public_id, task_type=task_type, display_name=public_id, enabled=True,
        parameters=parameters or {}, defaults=defaults or {},
    )


@pytest.mark.parametrize(("kind", "code", "provider_code", "parameters", "defaults", "suffix", "mime"), [
    ("audio", "doubao-seed-tts-2-0", "huoshanfangzhou", {"speaker": {"type": "string"}}, {}, ".mp3", "audio/mpeg"),
    ("video", "fixture-native-video", "wavespeed", {"duration": {"type": "integer", "enum": [5, 12]}}, {}, ".mp4", "video/mp4"),
])
def test_public_typed_results_and_ranges(environment, monkeypatch, kind, code, provider_code, parameters, defaults, suffix, mime):
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client

    env = environment
    path, key = make_app(env, "media")
    _, other_key = make_app(env, "other")
    provider = AiProvider.objects.create(code=provider_code, name=provider_code)
    model = AiModel.objects.create(code=code, provider=provider, name=code, model_type=kind,
                                   input_types=["text"], output_types=[kind])
    publication = publish(model, kind + "-v1", "text_to_" + kind, parameters, defaults)
    public = "/api/open/v1"
    headers = {**auth(key), "Idempotency-Key": "media-test"}
    catalog = env.external.get(public + "/models/" + publication.public_id, headers=headers).json()
    assert catalog["modality"] == kind and catalog["file_inputs"]["max_files"] == 0
    body = {"model": publication.public_id, "prompt": "测试", "parameters": {} if kind == "audio" else {"duration": 12.5}}
    assert env.external.post(public + "/generations", json=body, headers=headers).status_code == 422
    body["parameters"] = {"speaker": "zh_female_vv_uranus_bigtts"} if kind == "audio" else {"duration": 12.0}
    quoted = env.external.post(public + "/quotes", json=body, headers=headers)
    assert quoted.status_code == 200, quoted.text
    created = env.external.post(public + "/generations", json=body, headers=headers)
    assert created.status_code == 202, created.text
    job = created.json()
    if kind == "video":
        body["parameters"]["duration"] = 12
        assert env.external.post(public + "/generations", json=body, headers=headers).json()["task_id"] == job["task_id"]
    assert job["task_type"] == publication.task_type and PointTransaction.objects.count() == 1
    task = GenerateTask.objects.get(task_id=job["task_id"])
    assert task.result_summary["_provider_job"]["route"]["open_published_route"]
    task.status = "success"
    task.save(update_fields=["status"])
    data = b"fixture media octets"
    for order in range(2):
        filename = f"{order:032x}{suffix}"
        asset = File.objects.create(user=env.user, file_name=filename, mime_type=mime, file_type=kind,
                                    file_ext=suffix, file_size=len(data), storage_type="oss",
                                    storage_path=f"hidata_ai/users/{env.user.id}/{kind}s/{filename}")
        GenerateTaskOutput.objects.create(user=env.user, task=task, file=asset, output_type=kind, sort_order=order)
    history = env.client.get(path + "/generations").json()["items"][0]
    assert [item["type"] for item in history["outputs"]] == [kind, kind]
    url = env.external.get(job["status_url"], headers=headers).json()["outputs"][0]["url"]
    opened = []

    class Body(BytesIO):
        def iter_bytes(self):
            while chunk := self.read(3):
                yield chunk

    def get_object(request):
        start, end = 0, len(data) - 1
        if request.range_header:
            start, end = map(int, request.range_header.removeprefix("bytes=").split("-"))
        body = Body(data[start:end + 1])
        opened.append(body)
        return SimpleNamespace(body=body, content_range=f"bytes {start}-{end}/{len(data)}")

    monkeypatch.setattr(oss_client, "get_object", get_object)
    assert env.external.get(url, headers=auth(other_key)).status_code == 404
    assert env.external.get(url, headers=headers).content == data
    for request_range, start, end in (("bytes=0-", 0, len(data) - 1), ("bytes=-4", len(data) - 4, len(data) - 1),
                                      ("bytes=2-5", 2, 5)):
        got = env.external.get(url, headers={**headers, "Range": request_range})
        assert got.status_code == 206 and got.content == data[start:end + 1]
        assert got.headers["content-range"] == f"bytes {start}-{end}/{len(data)}"
        assert got.headers["content-length"] == str(end - start + 1)
        assert got.headers["content-type"] == mime and got.headers["accept-ranges"] == "bytes"
    for request_range in ("bytes=999-", "bytes=-0", "bytes=0-1,3-5"):
        got = env.external.get(url, headers={**headers, "Range": request_range})
        assert got.status_code == 416 and got.headers["content-range"] == f"bytes */{len(data)}"
    assert len(opened) == 4 and all(stream.closed for stream in opened)
    assert env.external.get(public + "/usage", headers=headers).json()["request_count"] == 1
    assert PointTransaction.objects.count() == 1


def test_private_upload_and_video_input_scope_and_resume(environment, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import aiend_client
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage

    env = environment
    path, key = make_app(env, "video")
    _, other_key = make_app(env, "other app")
    provider = AiProvider.objects.create(code="wavespeed", name="WaveSpeed")
    model = AiModel.objects.create(code="fixture-native-video", provider=provider, name="Video", model_type="video",
                                   input_types=["text", "image"], output_types=["video"])
    publication = publish(model, "image-video-v1", "image_to_video")
    monkeypatch.setattr(settings, "FILE_MALWARE_SCAN_ENABLED", False)
    monkeypatch.setattr(settings, "FILE_MALWARE_SCAN_REQUIRED", False)
    monkeypatch.setattr(settings, "ALIYUN_OSS_DOMAIN", "")
    objects = {}
    deleted = []

    def put(request):
        assert request.acl == "private"
        objects[request.key] = request.body.read()

    monkeypatch.setattr(oss_client, "put_object", put)
    monkeypatch.setattr(oss_client, "delete_object", lambda request: deleted.append(request.key))
    signed = []

    def sign(key, *, public_endpoint):
        assert public_endpoint
        signed.append(key)
        return "https://assets.example.test/" + key + "?signed=testing"

    monkeypatch.setattr(ShowcaseStorage, "build_access_url", sign)
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCA"
                           "O+jLoQAAAAASUVORK5CYII=")
    files = {"file": ("cup.png", png, "image/png")}
    public = "/api/open/v1"
    headers = {**auth(key), "Idempotency-Key": "with-input"}
    metadata = env.external.get(public + "/models/" + publication.public_id, headers=headers).json()
    assert metadata["file_inputs"]["roles"] == [{"role": "first_frame", "required": True, "max_count": 1, "type": "image"}]
    upload = env.external.post(public + "/files", files=files, headers=headers)
    assert upload.status_code == 201, upload.text
    receipt = upload.json()
    assert set(receipt) == {"file_id", "type", "mime_type", "size_bytes", "name", "created_at"}
    assert (receipt["type"], receipt["size_bytes"]) == ("image", len(png))
    asset = File.objects.get(pk=receipt["file_id"])
    assert not asset.public_url and objects[asset.storage_path] == png
    assert OpenApplicationFile.objects.get(file_id=asset.id).application_id == api.service.authenticate(key["secret"]).app_id
    body = {"model": metadata["id"], "prompt": "pan left", "input_files": [{"file_id": asset.id, "role": "first_frame"}]}
    assert env.external.post(public + "/quotes", json=body, headers=auth(other_key)).status_code == 404
    assert env.external.post(public + "/generations", json=body, headers=auth(other_key)).status_code == 404
    assert env.external.post(public + "/quotes", json={**body, "input_files": []}, headers=headers).status_code == 422
    quoted = env.external.post(public + "/quotes", json=body, headers=headers)
    assert quoted.status_code == 200, quoted.text
    created = env.external.post(public + "/generations", json=body, headers=headers)
    assert created.status_code == 202, created.text
    assert created.json()["input_files"] == body["input_files"]
    task = GenerateTask.objects.get(task_id=created.json()["task_id"])
    snapshot = task.input_files[0]
    assert snapshot["private_open_object_key"] == asset.storage_path and snapshot["public_url"] is None
    payload = GenerateService._build_aiend_payload(task)
    assert asset.storage_path in str(payload) and "signed=testing" in str(payload)
    task.status, task.provider_task_id = "processing", "accepted-external-id"
    task.save(update_fields=["status", "provider_task_id"])
    asset.status = 2
    asset.save(update_fields=["status"])
    assert env.external.post(public + "/quotes", json=body, headers=headers).status_code == 422
    assert env.external.post(public + "/generations", json=body, headers=headers).json()["task_id"] == task.task_id
    assert env.external.post(public + "/quotes", json=body, headers=auth(other_key)).status_code == 404
    poll = []

    def provider_job(request):
        poll.append(request)
        return {"provider_task_id": task.provider_task_id, "state": "completed", "result": {"outputs": []}}

    monkeypatch.setattr(aiend_client, "provider_job", provider_job)
    before = len(signed)
    assert GenerateService._advance_routed_generation(task) == {"outputs": []}
    assert len(signed) == before and len(poll) == 1
    assert poll[0]["action"] == "poll" and poll[0]["provider_task_id"] == task.provider_task_id and poll[0]["payload"] == {}
    # Link and mark-for-use are atomic; the existing upload compensation removes the remote object.
    with monkeypatch.context() as patch:
        def reject(**kwargs):
            raise RuntimeError("fixture association failure")
        patch.setattr(OpenApplicationFile.objects, "create", reject)
        failed = env.client.post(path + "/files", files=files)
    assert failed.status_code == 500 and len(deleted) == 1 and deleted[0] != asset.storage_path
    assert OpenApplicationFile.objects.count() == 1 and not File.objects.filter(status=1).exists()


def test_prior_application_output_is_an_input_only_to_its_application(environment, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage

    env = environment
    _, key = make_app(env, "producer")
    _, other = make_app(env, "same owner different application")
    public = "/api/open/v1"
    source = env.external.post(public + "/generations", json={"model": "image-v1", "prompt": "first frame"}, headers=auth(key))
    task = GenerateTask.objects.get(task_id=source.json()["task_id"])
    filename = "b" * 32 + ".png"
    asset = File.objects.create(user=env.user, file_name=filename, mime_type="image/png", file_type="image", file_ext=".png",
                                file_size=40, metadata={"source": "ai_generation"}, storage_type="oss",
                                storage_path=f"hidata_ai/users/{env.user.pk}/images/{filename}")
    GenerateTaskOutput.objects.create(user=env.user, task=task, file=asset, output_type="image")
    provider = AiProvider.objects.create(code="wavespeed", name="Video")
    video = AiModel.objects.create(code="fixture-video", provider=provider, name="Video", model_type="video",
                                   input_types=["image"], output_types=["video"])
    publication = publish(video, "reuse-video", "image_to_video")
    body = {"model": publication.public_id, "prompt": "pan", "input_files": [{"file_id": asset.id, "role": "first_frame"}]}
    assert env.external.post(public + "/quotes", json=body, headers=auth(key)).status_code == 404
    task.status = "success"
    task.save(update_fields=["status"])
    assert env.external.post(public + "/generations", json=body, headers=auth(other)).status_code == 404
    signed = []

    def sign(key, *, public_endpoint):
        assert public_endpoint and key == asset.storage_path
        signed.append(key)
        return "https://media.example.test/" + key + "?signed"

    monkeypatch.setattr(ShowcaseStorage, "build_access_url", sign)
    new = env.external.post(public + "/generations", json=body, headers={**auth(key), "Idempotency-Key": "reused-output"})
    assert new.status_code == 202, new.text
    made = GenerateTask.objects.get(task_id=new.json()["task_id"])
    assert signed and made.input_files[0]["public_url"] is None
    assert made.input_files[0]["private_open_object_key"] == asset.storage_path
    assert not OpenApplicationFile.objects.exists()
    different = {**body, "input_files": [{"file_id": asset.id + 1, "role": "first_frame"}]}
    assert env.external.post(public + "/generations", json=different,
                             headers={**auth(key), "Idempotency-Key": "reused-output"}).status_code == 409


def test_completed_sync_checkpoint_skips_input_resigning_and_resubmission(environment, monkeypatch):
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import aiend_client
    from applications.hidata_backend.hidata_common_backend.src.utils.provider_execution import ProviderExecutionLost

    env = environment
    _, key = make_app(env, "recover")
    provider = AiProvider.objects.create(code="huoshanfangzhou", name="TTS")
    model = AiModel.objects.create(code="doubao-seed-tts-2-0", provider=provider, name="TTS", model_type="audio",
                                   input_types=["text"], output_types=["audio"])
    pub = publish(model, "audio-v1", "text_to_audio", {"speaker": {"type": "string"}}, {"speaker": "example"})
    job = env.external.post("/api/open/v1/generations", json={"model": pub.public_id, "prompt": "hello"}, headers=auth(key))
    task = GenerateTask.objects.get(task_id=job.json()["task_id"])
    task.result_summary["_provider_job"].update(phase="completed", result={"outputs": []})
    task.save(update_fields=["result_summary"])
    monkeypatch.setattr(GenerateService, "_build_aiend_payload", lambda *args: pytest.fail("unexpected signing"))
    monkeypatch.setattr(aiend_client, "generate", lambda *args, **kwargs: pytest.fail("unexpected submit"))
    with pytest.raises(ProviderExecutionLost):
        GenerateService._advance_routed_generation(task)
    claimed_at = timezone.now()
    assert GenerationMapper.claim_task_for_execution(
        task.pk, GenerateService._execution_stale_before(), claim_started_at=claimed_at,
    ) == 1
    task.refresh_from_db()
    assert task.started_at == claimed_at and task.status == "processing"
    assert GenerateService._advance_routed_generation(task) == {"outputs": []}
    task.refresh_from_db()
    assert task.result_summary["_provider_job"]["delivery_in_progress"] is True


def test_private_input_signature_uses_public_regional_oss_host_without_contacting_storage(monkeypatch):
    from urllib.parse import urlsplit
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import model_input_signer
    from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage

    monkeypatch.setattr(settings, "ALIYUN_OSS_ACCESS_KEY_ID", "test-key")
    monkeypatch.setattr(settings, "ALIYUN_OSS_ACCESS_KEY_SECRET", "test-only")
    monkeypatch.setattr(settings, "ALIYUN_OSS_REGION", "cn-hangzhou")
    monkeypatch.setattr(settings, "ALIYUN_OSS_BUCKET", "fixture-bucket")
    monkeypatch.setattr(settings, "ALIYUN_OSS_ENDPOINT", "https://oss-cn-hangzhou-internal.aliyuncs.com")
    model_input_signer.cache_clear()
    try:
        key = f"hidata_ai/users/8/images/{'a' * 32}.png"
        url = urlsplit(ShowcaseStorage.build_access_url(key, public_endpoint=True))
        assert url.scheme == "https" and url.hostname == "fixture-bucket.oss-cn-hangzhou.aliyuncs.com"
        assert url.path == "/" + key and "x-oss-signature=" in url.query.lower()
    finally:
        model_input_signer.cache_clear()


def test_idempotent_replay_checks_task_owner_even_if_a_historical_link_is_inconsistent(environment):
    env = environment
    _, key = make_app(env, "tenant-guard")
    headers = {**auth(key), "Idempotency-Key": "scope-replay"}
    body = {"model": "image-v1", "prompt": "request"}
    url = "/api/open/v1/generations"
    initial = env.external.post(url, json=body, headers=headers)
    assert initial.status_code == 202
    other = User.objects.create(account="fixture-other-tenant")
    GenerateTask.objects.update(user_id=other.pk, prompt="other-user-private")
    assert env.external.get(initial.json()["status_url"], headers=headers).status_code == 404
    replay = env.external.post(url, json=body, headers=headers)
    assert replay.status_code == 404 and "other-user-private" not in replay.text
    assert len(env.sent) == PointTransaction.objects.count() == 1
