import base64
import json
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

from PIL import Image
import pytest
from cryptography.fernet import Fernet
from django.db import connection

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    environment, make_app, auth, AiModel, AiProvider, OpenModelPublication, OpenGeneration,
    File, GenerateService, PricingService,
)
from applications.hidata_backend.shared.providers import dreamkey as d
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import seedance_service as service
from applications.hidata_backend.hidata_common_backend.src.service import seedance_inputs as assets
from applications.hidata_backend.hidata_common_backend.src.service import seedance_callbacks as callbacks
from applications.hidata_backend.hidata_common_backend.src.service import open_webhook_service as hooks
from applications.hidata_backend.hidata_common_backend.src.service import open_webhook_transport as transport
from applications.hidata_backend.hidata_common_backend.src.service import open_publication_version_service as versions
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import OpenError
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings

CALCULATE = PricingService.calculate_quote
BASE = "/api/open/v1"
PATH = BASE + "/contents/generations/tasks"


@pytest.fixture
def seedance(environment, monkeypatch):
    env = environment
    provider = AiProvider.objects.create(code="dreamkey", name="DreamKey")
    model = AiModel.objects.create(code=d.CODE, provider=provider, name=d.NAME, model_type="video",
        input_types=["text", "image", "audio", "video"], output_types=["video"], default_params={}, pricing_config=d.pricing())
    row = OpenModelPublication.objects.create(public_id=d.CODE, model=model, display_name="Seedance 2.5",
        task_type="text_to_video", input_schema=d.input_schema(), enabled=True)
    versions.record_initial(row, retail_multiplier="1.6")
    monkeypatch.setattr(PricingService, "calculate_quote", CALCULATE)
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(point_value_cny="0.01", target_margin_rate="0.5", usd_cny_rate="7"))
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", lambda key, **_: "https://assets.example.test/" + key)
    monkeypatch.setattr(oss_client, "put_object", lambda _: None)
    monkeypatch.setattr(oss_client, "delete_object", lambda _: None)
    monkeypatch.setattr(settings, "FILE_MALWARE_SCAN_ENABLED", False)
    monkeypatch.setattr(settings, "FILE_MALWARE_SCAN_REQUIRED", False)
    env.wallet.balance = 10000
    env.wallet.save()
    _, key = make_app(env, "seedance")
    env.headers = auth(key)
    return env


def test_native_and_official_share_quote_idempotency_and_frozen_billing(seedance):
    env = seedance
    body = {"model": d.MODEL_ID, "content": [{"type": "text", "text": "蓝船"}], "resolution": "480p", "duration": 4}
    headers = {**env.headers, "Idempotency-Key": "seedance-one"}
    response = env.external.post(PATH, json=body, headers=headers)
    assert response.status_code == 200, response.text
    assert env.external.post(PATH, json=body, headers=headers).json()["id"] == response.json()["id"]
    changed = env.external.post(PATH, json={**body, "duration": 5}, headers=headers)
    assert changed.status_code == 409
    assert OpenGeneration.objects.count() == 1 and len(env.sent) == 1
    task = OpenGeneration.objects.get().task
    snapshot = task.pricing_snapshot
    assert snapshot["commercial"]["sale"]["multiplier"] == "1.6"
    assert snapshot["commercial"]["require_cost_receipt"] is True
    with pytest.raises(Exception):
        PricingService.calculate_settlement(snapshot, {})
    result = PricingService.calculate_settlement(snapshot, {"usage": {"provider_cost_cny": "0.455", "total_tokens": 10000}})
    assert result.point == 73 and result.sale_amount_cny == Decimal("0.7280")
    metadata = env.external.get(BASE + "/models/" + d.CODE, headers=env.headers).json()
    assert metadata["protocols"]["seedance"]["available"] is True
    assert metadata["file_inputs"]["max_files"] == 50
    polled = env.external.get(PATH + "/" + response.json()["id"], headers=env.headers)
    assert polled.status_code == 200 and polled.json()["status"] == "queued"


def image_request():
    buffer = BytesIO()
    Image.new("RGB", (640, 640), "blue").save(buffer, format="PNG")
    encoded = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    return {"model": d.CODE, "content": [{"type": "image_url", "image_url": {"url": encoded}}],
        "resolution": "480p", "duration": 4}


def test_base64_is_validated_uploaded_and_replayed_without_duplicate_import(seedance):
    env = seedance
    body = image_request()
    headers = {**env.headers, "Idempotency-Key": "seedance-base64"}
    first = env.external.post(PATH, json=body, headers=headers)
    assert first.status_code == 200, first.text
    assert env.external.post(PATH, json=body, headers=headers).json()["id"] == first.json()["id"]
    assert File.objects.count() == 1
    task = OpenGeneration.objects.get().task
    assert "base64" not in str(task.params) and "base64" not in str(task.input_files)
    payload = GenerateService._build_aiend_payload(task)
    assert payload["images"][0]["role"] == "first_frame" and payload["images"][0]["url"].startswith("https:")
    assert payload["prompt"] == d.EMPTY_PROMPT


def test_app_scope_for_inputs_and_draft(seedance):
    env = seedance
    _, key = make_app(env, "other-app")
    body = {"model": d.CODE, "content": [{"type": "draft_task", "draft_task": {"id": "task_not_owned"}}], "resolution": "1080p"}
    response = env.external.post(PATH, json=body, headers=auth(key))
    assert response.status_code == 404
    assert OpenGeneration.objects.count() == 0


@pytest.mark.parametrize("origin", [None, "dreamkey", "osprey"])
def test_completed_draft_uses_final_summary_and_app_identity(seedance, origin):
    env = seedance
    body = {"model": d.CODE, "content": [{"type": "text", "text": "boat"}],
        "resolution": "480p", "duration": -1 if origin == "osprey" else 4, "draft": True}
    accepted = env.external.post(PATH, json=body, headers=env.headers).json()
    task = OpenGeneration.objects.get().task
    task.status = "success"
    task.provider_task_id = "task_dreamkey_draft"
    task.result_summary = {"provider_task_id": task.provider_task_id, "usage": {"total_tokens": 10000},
        "provider_metadata": {"draft": True, "resolution": "480p", "duration": 4}}
    if origin:
        task.result_summary["provider_metadata"]["seedance_channel"] = origin
        task.result_summary["provider_name"] = origin
    task.save()
    result = env.external.get(PATH + "/" + accepted["id"], headers=env.headers).json()
    assert result["usage"]["total_tokens"] == 10000 and result["draft"] is True
    quote = {"model": d.CODE, "prompt": "Draft reuse", "parameters": {
        "draft_task_id": accepted["id"], "resolution": "1080p"}}
    task.input_files = [{"file_type": "video"}]
    task.save(update_fields=["input_files"])
    assert env.external.post(BASE + "/quotes", json=quote, headers=env.headers).status_code == 422
    task.input_files = []
    task.save(update_fields=["input_files"])
    response = env.external.post(BASE + "/quotes", json=quote, headers=env.headers)
    assert response.status_code == 200
    assert response.json()["quoted_points"] == 1713
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import provider_payload
    task.params = quote["parameters"]
    options = provider_payload(task, {})["provider_options"]
    assert options["_draft_channel"] == (origin or "dreamkey")
    assert options["draft_task_id"] == task.provider_task_id
    _, other = make_app(env, "other-draft-app")
    assert env.external.post(BASE + "/quotes", json=quote, headers=auth(other)).status_code == 404


def test_invalid_combinations_do_not_import_or_freeze(seedance, monkeypatch):
    env = seedance
    calls = []
    monkeypatch.setattr(assets, "materialize", lambda *_: calls.append(True))
    env.wallet.refresh_from_db()
    before = env.wallet.balance
    body = {"model": d.CODE, "content": [{"type": "audio_url", "audio_url": {"url": "https://example.com/a.wav"}, "role": "reference_audio"}],
        "priority": 10}
    result = env.external.post(PATH, json=body, headers=env.headers)
    assert result.status_code == 422 and not calls
    assert OpenGeneration.objects.count() == 0
    env.wallet.refresh_from_db()
    assert env.wallet.balance == before


def test_private_remote_url_is_never_requested(monkeypatch):
    monkeypatch.setattr(assets, "public_addresses", lambda _: (_ for _ in ()).throw(ValueError("private")))
    with pytest.raises(OpenError):
        assets.materialize("http://127.0.0.1/secret.png", "image")


@pytest.mark.parametrize("data", ["data:image/png;base64,invalid!", "data:audio/wav;base64,YmFk", "asset://asset-other-account"])
def test_invalid_or_account_scoped_material_is_not_silently_forwarded(data):
    if data.startswith("data:audio"):
        # Valid Base64 is still checked against the real file signature by the uploader.
        upload = assets.materialize(data, "audio")
        from applications.hidata_backend.hidata_common_backend.src.utils.file_security import FileSecurityScanner, FileSecurityError
        with pytest.raises(FileSecurityError):
            FileSecurityScanner.inspect_stream(upload.file, max_size=1000, mime_type="audio/wav", file_ext=".wav")
    else:
        with pytest.raises(OpenError):
            assets.materialize(data, "image")


def test_older_cloud_material_is_probed_with_the_real_oss_stream_reader(seedance, monkeypatch):
    import httpx
    from alibabacloud_oss_v2.io_utils import StreamBodyReader
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import ensure_media_info
    data = BytesIO()
    Image.new('RGB', (640, 640), 'blue').save(data, format='PNG')
    body = StreamBodyReader(httpx.Response(200, content=data.getvalue()))
    monkeypatch.setattr(oss_client, 'get_object', lambda _: SimpleNamespace(body=body))
    record = File.objects.create(file_name='older.png', file_type='image', mime_type='image/png',
        file_ext='.png', file_size=len(data.getvalue()), storage_type='oss',
        storage_path='hidata_ai/users/4/images/'+'a'*32+'.png', metadata={})
    ensure_media_info(record)
    record.refresh_from_db()
    assert record.metadata['media_info']['width'] == 640
    assert record.metadata['media_info']['height'] == 640
    assert body.is_closed


def test_public_identity_hides_routing_but_keeps_legacy_requests_and_history(seedance):
    env = seedance
    publication = OpenModelPublication.objects.get(public_id=d.CODE)
    publication.display_name = d.NAME
    publication.description = 'DreamKey private routing description'
    publication.save()
    for identity in (d.CODE, d.MODEL_ID):
        result = env.external.get(BASE+'/models/'+identity, headers=env.headers)
        assert result.status_code == 200
        assert result.json()['id'] == d.MODEL_ID and result.json()['name'] == 'Seedance 2.5'
        assert 'dreamkey' not in result.text.lower()
        assert result.json()['defaults']['resolution'] == '720p'
        assert result.json()['defaults']['duration'] == -1
        assert result.json()['defaults']['execution_expires_after'] == 172800
    body = {'model': d.CODE, 'content': [{'type': 'text', 'text': 'a blue boat'}],
            'resolution': '480p', 'duration': 4, 'priority': 7, 'safety_identifier': 'client-1'}
    headers = {**env.headers, 'Idempotency-Key': 'public-identity-existing-key'}
    accepted = env.external.post(PATH, json=body, headers=headers)
    assert accepted.status_code == 200, accepted.text
    task_id = accepted.json()['id']
    row = OpenGeneration.objects.get()
    assert all(row.task.params[key] == value for key, value in d.PUBLIC_DEFAULTS.items()
               if key not in ('resolution', 'duration', 'priority'))
    # Simulate an immutable historical link from before the alias was published.
    row.public_model = d.CODE
    row.save(update_fields=['public_model'])
    for identity in (d.CODE, d.MODEL_ID):
        history = env.external.get(BASE+'/generations', params={'model': identity}, headers=env.headers)
        assert history.status_code == 200 and history.json()['items'][0]['task_id'] == task_id
        assert history.json()['items'][0]['model'] == d.MODEL_ID
        assert 'dreamkey' not in history.text.lower()
    status = env.external.get(PATH+'/'+task_id, headers=env.headers)
    assert status.status_code == 200 and status.json()['priority'] == 7
    assert status.json()['safety_identifier'] == 'client-1'
    assert status.json()['execution_expires_after'] == 172800
    assert env.external.post(PATH, json=body, headers=headers).json()['id'] == task_id
    assert OpenGeneration.objects.count() == 1 and len(env.sent) == 1
    assert row.task.model.code == d.CODE
    publication.refresh_from_db()
    assert publication.display_name == d.NAME


def test_official_schema_and_errors_never_publish_private_supplier_identity(seedance):
    env = seedance
    schema = d.official_schema()
    assert schema['properties']['model']['enum'] == [d.MODEL_ID]
    assert 'dreamkey' not in __import__('json').dumps(schema).lower()
    for body in [
        {'model': 'missing-model', 'content': [{'type': 'text', 'text': 'boat'}]},
        {'model': d.MODEL_ID, 'content': [{'type': 'image_url', 'image_url': {'url': 'asset://unauthorized'}}]},
    ]:
        result = env.external.post(PATH, json=body, headers=env.headers)
        assert result.status_code in (404, 422)
        assert 'dreamkey' not in result.text.lower()


def test_invalid_callback_is_rejected_before_charging(seedance):
    env = seedance
    callback = 'https://127.0.0.1/video'
    body = {'model': d.MODEL_ID, 'content': [{'type': 'text', 'text': 'boat'}],
            'resolution': '480p', 'duration': 4, 'callback_url': callback}
    result = env.external.post(PATH, json=body, headers=env.headers)
    assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_callback'
    native = {'model': d.MODEL_ID, 'prompt': 'boat', 'parameters': {
              'resolution': '480p', 'duration': 4, 'callback_url': callback}}
    result = env.external.post(BASE+'/generations', json=native, headers=env.headers)
    assert result.status_code == 422
    assert not env.sent and not OpenGeneration.objects.exists()
    env.wallet.refresh_from_db()
    assert env.wallet.balance == 10000 and env.wallet.frozen_balance == 0


ARK = "/api/v3/contents/generations/tasks"


def text_request(**extra):
    return {"model": d.MODEL_ID, "content": [{"type": "text", "text": "paper boat"}],
            "resolution": "480p", "duration": 4, **extra}


def test_private_receipt_is_not_visible_in_tasks_files_or_consumption(seedance):
    from applications.hidata_backend.hidata_common_backend.src.controller.files_controller import files_router
    from applications.hidata_backend.hidata_common_backend.src.controller.billing_controller import billing_router

    env = seedance
    env.client.app.include_router(files_router)
    env.client.app.include_router(billing_router)
    response = env.external.post(ARK, json=text_request(safety_identifier="viewer"), headers=env.headers)
    number = response.json()["id"]
    row = OpenGeneration.objects.get()
    task = row.task
    private = {"seedance_channel": "osprey", "provider_task_id": "task_private",
               "provider_name": "osprey", "provider_cost_cny": "123.45"}
    task.status = "success"
    task.result_summary = {
        **private, "provider_metadata": {**private, "model_code": d.CODE, "draft_task_id": "task_private",
            "safety_identifier": "osprey", "tools": [{"type": "web_search", **private}],
            "ratio": "1:1", "duration": 4, "service_tier": "osprey", "seed": private},
        "usage": {**private, "total_tokens": 38800, "tool_usage": {"web_search": 1, **private}},
    }
    task.save()
    receipt = env.external.get(ARK + "/" + number, headers=env.headers).json()
    assert receipt["usage"] == {"total_tokens": 38800, "tool_usage": {"web_search": 1}}
    assert receipt["tools"] == [{"type": "web_search"}]
    assert receipt["duration"] == 4 and receipt["ratio"] == "1:1"
    assert receipt["safety_identifier"] == "viewer" and receipt["service_tier"] == "default"
    assert "draft_task_id" not in receipt and "seed" not in receipt
    for path in (ARK, PATH + "/" + number, BASE + "/generations/" + number, BASE + "/usage"):
        view = env.external.get(path, headers=env.headers)
        assert view.status_code == 200
        assert not any(word in view.text.lower() for word in ("osprey", "dreamkey", "task_private", "provider_cost"))
    console = env.client.get(f"/api/developers/applications/{row.application_id}/generations/{number}")
    assert console.status_code == 200 and console.json()["model"] == d.MODEL_ID
    assert "osprey" not in console.text.lower() and "dreamkey" not in console.text.lower()
    record = File.objects.create(user_id=task.user_id, file_name="output.mp4", file_type="video",
        storage_path="output.mp4", public_url="https://osprey.example.test/temporary",
        metadata={"source": "open_platform", "task_id": number, "duration": 4, "media_info": {"width": 640, **private},
            **task.result_summary, "dreamkey_oss_copy": True, "hispeed_supplier_inputs": private})
    detail = env.client.get(f"/api/files/{record.pk}").json()
    assert detail["metadata"] == {"source": "open_platform", "task_id": number, "duration": 4, "media_info": {"width": 640}}
    assert detail["public_url"] is None and env.client.get("/api/files").json()["items"][0] == detail
    record.refresh_from_db()
    assert record.metadata["provider_metadata"]["seedance_channel"] == "osprey"
    history = "/api/billing/points/consumption"
    assert env.client.get(history, params={"keyword": "DreamKey"}).json()["total"] == 0
    page = env.client.get(history, params={"keyword": "Seedance"}).json()
    assert page["items"][0]["model_name"] == "Seedance 2.5"


@pytest.mark.parametrize("internal,external", [
    ("OSPREY_INVALID_KEY", "generation_failed"),
    ("GENERATION_ACCESS_DENIED", "GENERATION_ACCESS_DENIED"),
    ("InvalidParameter.DreamKeyDetail", "InvalidParameter"),
    ("InputImageSensitiveContentDetected.PrivacyInformation", "INPUT_PRIVACY_POLICY_VIOLATION"),
    ("OSPREY_CONTENT_ERROR", "CONTENT_POLICY_VIOLATION"),
    ("TaskExpired", "TaskExpired"),
])
def test_public_error_never_echoes_gateway_codes(internal, external):
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import public_error
    task = SimpleNamespace(error_message=f"private（错误码：{internal}）")
    assert public_error(task)["code"] == external


def test_public_error_preserves_moderation_reason_after_normalization():
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import public_error
    task = SimpleNamespace(error_message="私有提示", error_code="INPUT_CONTENT_POLICY_VIOLATION")
    assert "审核" in public_error(task)["message"]


def test_pending_seedance_allows_setting_key_limit_at_exact_reservation(seedance):
    env = seedance
    accepted = env.external.post(PATH, json=text_request(), headers=env.headers)
    assert accepted.status_code == 200, accepted.text
    link = OpenGeneration.objects.get()
    path = f"/api/developers/applications/{link.application_id}/keys/{link.key_id}"
    hold = Decimal(link.task.quoted_point) * Decimal("0.01")
    exact = env.client.patch(path, json={"spend_limit_cny": str(hold)})
    assert exact.status_code == 200, exact.text
    assert Decimal(exact.json()["reserved_cny"]) == hold
    assert Decimal(exact.json()["remaining_cny"]) == 0
    lower = env.client.patch(path, json={"spend_limit_cny": str(hold - Decimal("0.01"))})
    assert lower.status_code == 409 and lower.json()["error"]["code"] == "key_limit_below_usage", lower.text
    assert link.task.pricing_snapshot["policy"]["settlement_overage_policy"] == "cap_at_quote"
    assert env.external.post(PATH, json=text_request(), headers=env.headers).status_code == 402
    assert len(env.sent) == OpenGeneration.objects.count() == 1
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == link.task.quoted_point


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("request_body", [text_request, image_request])
def test_concurrent_seedance_replay_precedes_full_quota(seedance, monkeypatch, changed, request_body):
    from django.db.models.query import QuerySet

    env = seedance
    monkeypatch.setattr(settings, "OPEN_PLATFORM_APPLICATION_CONCURRENCY", 1)
    headers = {**env.headers, "Idempotency-Key": "concurrent-seedance"}
    body = request_body()
    accepted = env.external.post(PATH, json=body, headers=headers)
    assert accepted.status_code == 200, accepted.text
    # The other submit commits between the fast lookup and the account lock.
    original = QuerySet.first

    def first_before_commit(query):
        if query.model is OpenGeneration:
            monkeypatch.setattr(QuerySet, "first", original)
            return None
        return original(query)

    monkeypatch.setattr(QuerySet, "first", first_before_commit)
    monkeypatch.setattr(assets, "materialize", lambda *_: pytest.fail("must not repeat import"))
    replay = env.external.post(PATH, json={**body, "duration": 5 if changed else 4}, headers=headers)
    if changed:
        assert replay.status_code == 409 and replay.json()["error"]["code"] == "idempotency_conflict", replay.text
    else:
        assert replay.status_code == 200 and replay.json()["id"] == accepted.json()["id"], replay.text
    assert env.external.post(PATH, json=body, headers=env.headers).status_code == 429
    assert len(env.sent) == OpenGeneration.objects.count() == 1
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == OpenGeneration.objects.get().task.quoted_point


def test_ark_pagination_scope_queued_cancel_and_retained_ledger(seedance):
    env = seedance
    _, second = make_app(env, "unrelated-app")
    first = env.external.post(ARK, json=text_request(), headers=env.headers)
    assert first.status_code == 200 and set(first.json()) == {"id"}, first.text
    number = first.json()["id"]
    assert env.external.get(ARK, headers=auth(second)).json() == {"total": 0, "items": []}
    assert env.external.delete(ARK+"/"+number, headers=auth(second)).status_code == 404
    filters = [("filter.task_ids", "missing"), ("filter.task_ids", number), ("filter.model", d.MODEL_ID),
               ("filter.status", "queued"), ("page_size", "500")]
    listing = env.external.get(PATH, headers=env.headers, params=filters)
    assert listing.status_code == 200 and listing.json()["total"] == 1, listing.text
    assert listing.json()["items"][0] == env.external.get(PATH+"/"+number, headers=env.headers).json()
    assert env.external.get(ARK, headers=env.headers, params={"page_size": 501}).status_code == 422
    assert env.external.get(ARK, headers=env.headers, params={"filter.service_tier": "flex"}).json()["total"] == 0
    assert env.external.get(ARK, headers=env.headers, params={"page_num": 2}).json()["items"] == []
    cancelled = env.external.delete(ARK+"/"+number, headers=env.headers)
    assert cancelled.status_code == 200 and cancelled.json() == {}, cancelled.text
    assert env.external.get(ARK+"/"+number, headers=env.headers).json()["status"] == "cancelled"
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (10000, 0)
    assert env.external.delete(PATH+"/"+number, headers=env.headers).status_code == 200
    assert env.external.get(ARK+"/"+number, headers=env.headers).status_code == 404
    assert env.external.get(ARK, headers=env.headers).json()["total"] == 0
    assert env.external.get(BASE+"/generations/"+number, headers=env.headers).json()["status"] == "cancelled"
    assert OpenGeneration.objects.count() == 1


def test_never_refund_accepted_job_and_map_expired(seedance):
    env = seedance
    number = env.external.post(PATH, json=text_request(), headers=env.headers).json()["id"]
    task = OpenGeneration.objects.get().task
    task.provider_task_id = "accepted"
    task.save()
    assert env.external.delete(PATH+"/"+number, headers=env.headers).status_code == 409
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 308
    task.status, task.error_message = "failed", "private gateway（错误码：TaskExpired）"
    task.save()
    result = env.external.get(ARK, params={"filter.status": "expired"}, headers=env.headers)
    assert result.json()["items"][0]["status"] == "expired"
    assert "private gateway" not in result.text
    assert env.external.get(ARK, params={"filter.status": "failed"}, headers=env.headers).json()["total"] == 0


def test_weak_flags_priced_as_submitted_and_explicit_fields_win(seedance):
    env = seedance
    body = {"model": d.MODEL_ID, "duration": 4, "content": [
        {"type": "text", "text": "boat --rs 480p --rt 4:3 --dur 19 --wm true"}]}
    response = env.external.post(PATH, json=body, headers=env.headers)
    assert response.json()["quoted_points"] == 308
    task = OpenGeneration.objects.get().task
    assert task.prompt == "boat" and task.params["resolution"] == "480p" and task.params["duration"] == 4
    assert task.params["ratio"] == "4:3" and task.params["watermark"] is True
    assert d.prompt_options("boat --dur 4 sails", {}) == ("boat --dur 4 sails", {})


def test_ark_asset_scope_and_role_requirements(seedance):
    env = seedance
    buf = BytesIO()
    Image.new("RGB", (640, 640), "green").save(buf, "PNG")
    app_file = env.external.post(BASE+"/files", headers=env.headers,
        files={"file": ("boat.png", buf.getvalue(), "image/png")}).json()["file_id"]
    item = {"type": "image_url", "image_url": {"url": "asset://"+str(app_file)}}
    _, other = make_app(env, "asset-other")
    assert env.external.post(PATH, json=text_request(content=[item]), headers=auth(other)).status_code == 404
    for invalid in ([item, {**item, "role": "last_frame"}], [{**item, "role": []}], [{"type": []}],
                    [{"type": "video_url", "video_url": {"url": "data:video/mp4;base64,AAAA"}, "role": "reference_video"}]):
        assert env.external.post(PATH, json=text_request(content=invalid), headers=env.headers).status_code == 422
    assert not env.sent
    response = env.external.post(ARK, json=text_request(content=[item]), headers=env.headers)
    assert response.status_code == 200, response.text
    assert File.objects.count() == 1 and OpenGeneration.objects.get().task.input_files[0]["role"] == "first_frame"


def test_per_task_callback_encrypted_leased_and_retries_without_upstream_disclosure(seedance, monkeypatch):
    monkeypatch.setenv("HIDATA_WEBHOOK_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(transport, "resolve_address", lambda *_: "93.184.216.34")
    seen = []
    def receive(url, raw, headers, *, timeout):
        assert url == callback and timeout == 5 and not headers
        seen.append(json.loads(raw))
        return 502
    monkeypatch.setattr(transport, "post", receive)
    env = seedance
    callback = "https://callback.example.test/customer?secret=unique-secret"
    response = env.external.post(ARK, json=text_request(callback_url=callback), headers=env.headers)
    assert response.status_code == 200, response.text
    row = OpenGeneration.objects.get()
    assert callback not in str(row.snapshot) and callback not in str(row.task.params)
    assert "callback_url" not in str(GenerateService._build_aiend_payload(row.task))
    def tick():
        row.refresh_from_db()
        row.snapshot["_seedance_callback"]["due"] = 0
        row.save(update_fields=["snapshot"])
        messages = []
        hooks.sweep(lambda *message: messages.append(message))
        hooks.sweep(lambda *message: messages.append(message))
        assert len(messages) == 1
        hooks.deliver(*messages[0])
        hooks.deliver(*messages[0])
    tick()
    row.task.status = "processing"
    row.task.save()
    tick()
    row.task.status, row.task.error_message = "failed", "DreamKey private（错误码：OSPREY_CONTENT_ERROR）"
    row.task.result_summary = {"_provider_job": {"provider_state": {"seedance_channel": "osprey"}}}
    row.task.save()
    for _ in range(3):
        tick()
    row.refresh_from_db()
    assert "_seedance_callback" not in row.snapshot
    assert [b["status"] for b in seen] == ["queued", "running", "failed", "failed", "failed"]
    assert seen[-1] == env.external.get(ARK+"/"+response.json()["id"], headers=env.headers).json()
    assert "dreamkey" not in str(seen).lower() and "osprey" not in str(seen).lower()
    assert seen[-1]["error"]["code"] == "CONTENT_POLICY_VIOLATION"


@pytest.fixture
def callback_link(seedance, monkeypatch):
    monkeypatch.setenv("HIDATA_WEBHOOK_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(transport, "resolve_address", lambda *_: "93.184.216.34")
    monkeypatch.setattr(transport, "post", lambda *a, **kw: pytest.fail("unexpected callback"))
    response = seedance.external.post(ARK, json=text_request(callback_url="https://callback.example.test/task"),
                                      headers=seedance.headers)
    assert response.status_code == 200, response.text
    return OpenGeneration.objects.get()


def _next_callback(link):
    link.refresh_from_db()
    link.snapshot[callbacks.FIELD]["due"] = 0
    link.save(update_fields=["snapshot"])
    message, = callbacks.claim_due(1)
    return message


def test_callback_duplicate_message_during_http_is_fenced(callback_link, monkeypatch):
    message = _next_callback(callback_link)
    seen = []

    def receive(url, raw, headers, *, timeout):
        assert not connection.in_atomic_block
        seen.append(json.loads(raw)["status"])
        if len(seen) == 1:
            hooks.deliver(*message)
        return 204

    monkeypatch.setattr(transport, "post", receive)
    hooks.deliver(*message)
    assert seen == ["queued"]


@pytest.mark.parametrize(("status", "error", "limit"), [
    ("success", "", 3), ("failed", "", 3), ("failed", "错误码：TaskExpired）", 1),
])
def test_callback_worker_loss_cannot_exceed_terminal_attempts(callback_link, monkeypatch, status, error, limit):
    link = callback_link
    link.snapshot[callbacks.FIELD]["last"] = "queued"
    link.save(update_fields=["snapshot"])
    link.task.status, link.task.error_message = status, error
    link.task.save()

    def worker_lost(*args, **kwargs):
        raise RuntimeError("worker lost after POST")

    monkeypatch.setattr(transport, "post", worker_lost)
    for _ in range(limit):
        with pytest.raises(RuntimeError, match="worker lost"):
            hooks.deliver(*_next_callback(link))
    # The last worker never wrote its acknowledgement. Recovery must only clean up.
    hooks.deliver(*_next_callback(link))
    link.refresh_from_db()
    assert callbacks.FIELD not in link.snapshot


def test_callback_late_success_cannot_acknowledge_newer_attempt(callback_link, monkeypatch):
    link = callback_link
    link.snapshot[callbacks.FIELD]["last"] = "queued"
    link.save(update_fields=["snapshot"])
    link.task.status = "failed"
    link.task.save()
    replacements = []

    def receive(*args, **kwargs):
        replacements.append(_next_callback(link))
        return 204

    monkeypatch.setattr(transport, "post", receive)
    hooks.deliver(*_next_callback(link))
    link.refresh_from_db()
    state = link.snapshot[callbacks.FIELD]
    assert state["lease"] == replacements[0][1] and state["attempt"] == 1


@pytest.mark.parametrize("missing", [False, True])
def test_callback_unavailable_or_rotated_master_key_has_bounded_retries(callback_link, monkeypatch, missing):
    if missing:
        monkeypatch.delenv("HIDATA_WEBHOOK_MASTER_KEY")
    else:
        monkeypatch.setenv("HIDATA_WEBHOOK_MASTER_KEY", Fernet.generate_key().decode())
    for _ in range(3):
        hooks.deliver(*_next_callback(callback_link))
    callback_link.refresh_from_db()
    assert callbacks.FIELD not in callback_link.snapshot


def test_callback_resumes_queued_notification_after_temporary_key_failure(callback_link, monkeypatch):
    with monkeypatch.context() as patch:
        patch.delenv("HIDATA_WEBHOOK_MASTER_KEY")
        hooks.deliver(*_next_callback(callback_link))
    seen = []
    monkeypatch.setattr(transport, "post", lambda url, raw, *a, **kw: seen.append(json.loads(raw)["status"]) or 204)
    hooks.deliver(*_next_callback(callback_link))
    assert seen == ["queued"]


@pytest.mark.parametrize(("suffix", "codec", "audio", "valid"), [
    ("mp4", "libx264", "aac", True), ("mov", "libx264", "pcm_s16le", True),
    ("mp4", "mpeg4", "aac", False), ("mov", "libx264", "ac3", False),
])
def test_real_video_streams_before_reservation(tmp_path, suffix, codec, audio, valid):
    import subprocess
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import validate_materials
    from applications.hidata_backend.hidata_common_backend.src.utils.seedance_media import media_info
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    path = tmp_path / ("clip." + suffix)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=854x480:r=24:d=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-c:v", codec, "-c:a", audio, str(path)], check=True)
    mime = "video/mp4" if suffix == "mp4" else "video/quicktime"
    with path.open("rb") as stream:
        info = media_info(stream, mime, path.suffix)
    assert info["fps"] == 24 and info["container"] == suffix
    files = [{"file_type": "video", "mime_type": mime, "role": "reference_video",
              "file_size": path.stat().st_size, "media_info": info, "duration": info["duration"]}]
    if valid:
        validate_materials({"resolution": "480p"}, files)
        with pytest.raises(BusinessException):
            validate_materials({"omni_reference_task_type": "edit", "resolution": "480p"}, files)
    else:
        with pytest.raises(BusinessException):
            validate_materials({"resolution": "480p"}, files)


@pytest.mark.parametrize("duration", [4.041667, None, 0, -1, float("nan"), float("inf"), True])
def test_video_upload_preserves_only_measured_duration_as_trusted(seedance, monkeypatch, duration):
    import subprocess

    from starlette.datastructures import Headers, UploadFile

    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenApplication,
    )
    from applications.hidata_backend.hidata_common_backend.src.service import (
        files_service,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import (
        ensure_media_info,
    )
    from applications.hidata_backend.hidata_common_backend.src.utils import (
        seedance_media,
    )

    clip = subprocess.check_output([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=640x640:r=24:d=4",
        "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1",
    ])
    stream = UploadFile(BytesIO(clip), filename="input.mp4", headers=Headers({"content-type": "video/mp4"}))
    monkeypatch.setattr(seedance_media, "media_info", lambda *_: {"duration": duration, "video_codecs": ["h264"]})
    monkeypatch.setattr(files_service, "extract_mp4_duration", lambda _: 12.3456)
    files_service.FileService.upload_file(
        seedance.user.id, stream, open_application_id=OpenApplication.objects.get().id,
        extra_metadata={"duration_source": "ffprobe_upload", "duration": 88, "media_info": {"duration": 88}},
    )
    record = File.objects.get()
    if duration == 4.041667:
        assert record.metadata["duration_source"] == "ffprobe_upload"
        assert record.metadata["duration"] == record.metadata["media_info"]["duration"] == duration
        monkeypatch.setattr(oss_client, "get_object", lambda _: pytest.fail("unexpected second probe"))
        ensure_media_info(record)
    else:
        assert "duration_source" not in record.metadata and "duration" not in record.metadata["media_info"]
        assert record.metadata["duration"] == 12.346


def test_old_video_with_codecs_but_untrusted_duration_is_reprobed_once(seedance, tmp_path, monkeypatch):
    import httpx
    import subprocess
    from alibabacloud_oss_v2.io_utils import StreamBodyReader
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import ensure_media_info
    path = tmp_path / "old.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=854x480:r=24:d=2",
                    "-c:v", "libx264", str(path)], check=True)
    body = StreamBodyReader(httpx.Response(200, content=path.read_bytes()))
    monkeypatch.setattr(oss_client, "get_object", lambda _: SimpleNamespace(body=body))
    record = File.objects.create(file_name="old.mp4", file_type="video", mime_type="video/mp4",
        file_ext=".mp4", file_size=path.stat().st_size, storage_type="oss",
        storage_path="hidata_ai/users/4/videos/"+"a"*32+".mp4",
        metadata={"duration": 12, "media_info": {"video_codecs": ["h264"], "duration": 12}})
    ensure_media_info(record)
    record.refresh_from_db()
    assert body.is_closed and record.metadata["duration_source"] == "ffprobe_backfill"
    assert record.metadata["duration"] == record.metadata["media_info"]["duration"] == 2
    monkeypatch.setattr(oss_client, "get_object", lambda _: pytest.fail("unexpected second probe"))
    ensure_media_info(record)


def test_protocol_download_time_and_count_isolated_from_other_protocols(seedance, monkeypatch):
    from django.core import signing
    from applications.hidata_backend.hidata_common_backend.src.service import open_compat_service as compat
    env = seedance
    number = env.external.post(ARK, json=text_request(), headers=env.headers).json()["id"]
    row = OpenGeneration.objects.get()
    row.task.status = "success"
    row.task.save()
    row.snapshot["_seedance_downloads"] = {"33": 99}
    row.save()
    caller = service.native.Caller(env.user.pk, row.application_id, row.key_id)
    ordinary = compat.media_ticket(caller, number, 33)
    scoped = compat.media_ticket(caller, number, 33, seedance=True)
    start = signing.time.time()
    monkeypatch.setattr(signing.time, "time", lambda: start + 3600)
    monkeypatch.setattr(service.native, "download", lambda *_: SimpleNamespace(headers={}))
    with pytest.raises(OpenError):
        compat.ticket_download(ordinary, number, 33, None)
    assert compat.ticket_download(scoped, number, 33, None).headers["Referrer-Policy"] == "no-referrer"
    with pytest.raises(OpenError) as exhausted:
        compat.ticket_download(scoped, number, 33, None)
    assert exhausted.value.status == 429
    monkeypatch.setattr(signing.time, "time", lambda: start + 86401)
    with pytest.raises(OpenError) as expired:
        compat.ticket_download(scoped, number, 33, None)
    assert expired.value.status == 404


@pytest.mark.parametrize("mode,duration,lengths,reserved_seconds", [
    ("edit", -1, ["4.064"], "8.128"),
    ("edit", -1, ["4", "6"], "16"),
    ("extend", 4, ["4.064"], "8.064"),
    ("reference", 4, ["2"], "8"),
    ("reference", 4, ["2", "8"], "14"),
    ("auto", -1, ["4.064"], "60"),
    ("reference", 4, ["30"], "34"),
])
def test_video_quote_uses_verified_lengths_and_conservative_minimum(mode, duration, lengths, reserved_seconds):
    from decimal import ROUND_CEILING
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import quoted_config
    files = [{"file_type": "video", "file_size": 1000, "role": "reference_video", "mime_type": "video/mp4",
              "media_info": {"width": 854, "height": 480, "fps": 24, "container": "mp4", "video_codecs": ["h264"]},
              "duration": length} for length in lengths]
    params = {"omni_reference_task_type": mode, "resolution": "480p", "duration": duration, "ratio": "adaptive"}
    config = quoted_config({}, params, files, user_id=4)
    estimate = (Decimal(reserved_seconds) * 9608 * Decimal("1.1")).to_integral_value(rounding=ROUND_CEILING)
    assert Decimal(config["quote_rule"]["price"]) == estimate * Decimal("27.3") / 1_000_000
    assert config["provider_price_snapshot"]["video_rates"]["480p"] == "27.3"
    assert params["duration"] == duration


@pytest.mark.parametrize("mode,requested,returned,lengths,reserved", [
    ("auto", -1, 4, [], "4"),
    ("auto", 6, 4, [], "6"),
    ("auto", 4, 6, [], "6"),
    ("reference", -1, 5, [2], "10"),
    ("reference", 4, 4, [2, 8], "14"),
    ("extend", 4, 4, [4.064], "8.064"),
    ("edit", -1, 4, [4.064], "8.128"),
    ("edit", -1, 7, [4, 6], "17"),
])
def test_draft_reuse_budgets_verified_output_and_all_inputs(monkeypatch, mode, requested, returned, lengths, reserved):
    from decimal import ROUND_CEILING
    from applications.hidata_backend.hidata_common_backend.src.service import dreamkey_service as api
    files = [{"file_type": "video", "file_size": 1000, "role": "reference_video", "mime_type": "video/mp4",
              "media_info": {"width": 854, "height": 480, "fps": 24, "container": "mp4",
                             "video_codecs": ["h264"], "duration": length}, "duration": length} for length in lengths]
    source = SimpleNamespace(input_files=files, params={"draft": True, "resolution": "480p",
        "duration": requested, "omni_reference_task_type": mode, "ratio": "adaptive"},
        result_summary={"provider_task_id": "original", "model": d.MODEL_ID, "provider_metadata": {
            "draft": True, "resolution": "480p", "task_status": "succeeded", "duration": returned}})
    monkeypatch.setattr(api, "draft_source", lambda *_: (source, "original"))
    config = api.quoted_config({}, {"resolution": "4k", "draft_task_id": "GT1"}, [], user_id=4)
    tokens = (Decimal(reserved) * 194400 * Decimal("1.1")).to_integral_value(rounding=ROUND_CEILING)
    rate = Decimal("12.35" if lengths else "20.15")
    assert Decimal(config["quote_rule"]["price"]) == tokens * rate / 1_000_000
    assert source.params["duration"] == requested


@pytest.mark.parametrize("change", [
    {"duration": None}, {"duration": "4"}, {"duration": True}, {"duration": 3}, {"duration": 31},
    {"draft": False}, {"resolution": "720p"}, {"task_status": "failed"}, {"model_code": "other"},
])
def test_draft_reuse_does_not_discard_auto_ceiling_for_invalid_receipts(change):
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import _draft_seconds
    source = SimpleNamespace(params={"duration": -1}, input_files=[], result_summary={
        "provider_task_id": "original", "provider_metadata": {
            "duration": 4, "draft": True, "resolution": "480p", **change}})
    assert _draft_seconds(source, "original") == (30, 0)


def test_draft_reuse_legacy_receipts_and_partial_probes_keep_conservative_hold():
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import _draft_seconds
    video = {"file_type": "video", "file_size": 1000, "role": "input_video", "mime_type": "video/mp4",
             "media_info": {"width": 854, "height": 480, "fps": 24, "container": "mp4",
                            "video_codecs": ["h264"], "duration": 4}, "duration": 4}
    source = SimpleNamespace(params={"duration": -1, "draft": True, "resolution": "480p"},
                             input_files=[video], result_summary={})
    assert _draft_seconds(source, "original") == (30, 30)
    source.provider_result_snapshot = {"_provider_route": {"response": {"result": {
        "provider_task_id": "original", "provider_metadata": {"duration": 4, "draft": True, "resolution": "480p"}}}}}
    assert _draft_seconds(source, "other") == (30, 30)
    assert _draft_seconds(source, "original") == (4, 4)
    assert video["role"] == "input_video"
    for change in ({"duration": 2}, {"media_info": {}}, {"duration": None},
                   {"media_info": {**video["media_info"], "duration": 29}, "duration": 29}):
        source.input_files = [video, {**video, **change}]
        assert _draft_seconds(source, "original") == (30, 30)
    source.params["duration"] = 4
    assert _draft_seconds(source, "original") == (4, 30)


def test_frame_request_does_not_send_implicit_omni_mode():
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import prepare
    inputs = [SimpleNamespace(role="first_frame"), SimpleNamespace(role="last_frame")]
    params = dict(d.PUBLIC_DEFAULTS)
    assert "omni_reference_task_type" not in prepare(None, params, inputs)
    assert params["omni_reference_task_type"] == "auto"
    for mode in ("auto", "reference", "edit", "extend"):
        params["omni_reference_task_type"] = mode
        assert prepare(None, params, [SimpleNamespace(role="reference_video")])["omni_reference_task_type"] == mode


def test_router_wrapped_quota_error_hides_private_detail():
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import public_error
    task = SimpleNamespace(error_message="DreamKey private message", provider_result_snapshot={
        "_provider_route": {"failure_history": [{"error_code": "PROVIDER_BALANCE_INSUFFICIENT"}]}})
    error = public_error(task)
    assert error["code"] == "PROVIDER_BALANCE_INSUFFICIENT" and "dreamkey" not in str(error).lower()


@pytest.mark.parametrize(("seconds", "copies", "valid"), [
    ("1.999", 1, False), ("2", 1, True), ("3", 10, True),
    ("3.001", 10, False), ("30", 1, True), ("30.001", 1, False), ("32", 1, False),
])
def test_mp3_playable_duration_excludes_padding(tmp_path, seconds, copies, valid):
    import subprocess
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import validate_materials
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    from applications.hidata_backend.hidata_common_backend.src.utils.seedance_media import media_info

    path = tmp_path / "sample.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=sample_rate=48000:duration={seconds}", "-c:a", "libmp3lame", str(path)], check=True)
    with path.open("rb") as stream:
        stream.seek(1)
        info = media_info(stream, "audio/mpeg", path.suffix)
        assert stream.tell() == 1
    if float(seconds) <= 31:
        assert info["decoded_samples"] and info["duration"] == float(seconds)
    files = [{"file_type": "audio", "file_size": path.stat().st_size, "role": "reference_audio",
              "mime_type": "audio/mpeg", "duration": info["duration"], "media_info": info}] * copies
    if valid:
        validate_materials({"resolution": "480p"}, files)
    else:
        with pytest.raises(BusinessException):
            validate_materials({"resolution": "480p"}, files)


def test_cached_mp3_gets_sample_duration_once(seedance, tmp_path, monkeypatch):
    import httpx
    import subprocess
    from alibabacloud_oss_v2.io_utils import StreamBodyReader
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import ensure_media_info
    path = tmp_path / "old.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=sample_rate=48000:duration=30",
                    "-c:a", "libmp3lame", str(path)], check=True)
    body = StreamBodyReader(httpx.Response(200, content=path.read_bytes()))
    monkeypatch.setattr(oss_client, "get_object", lambda _: SimpleNamespace(body=body))
    record = File.objects.create(file_name="old.mp3", file_type="audio", mime_type="audio/mpeg",
        file_ext=".mp3", file_size=path.stat().st_size, storage_type="oss",
        storage_path="hidata_ai/users/4/audios/"+"a"*32+".mp3",
        metadata={"duration": 30.024, "media_info": {"duration": 30.024}})
    ensure_media_info(record)
    record.refresh_from_db()
    assert body.is_closed and record.metadata["media_info"]["decoded_samples"]
    assert record.metadata["duration"] == record.metadata["media_info"]["duration"] == 30
    monkeypatch.setattr(oss_client, "get_object", lambda _: pytest.fail("unexpected second probe"))
    ensure_media_info(record)


@pytest.mark.parametrize("endpoint", [ARK, PATH, BASE + "/generations"])
def test_seedance_structured_parameters_reach_domestic_http_body(seedance, monkeypatch, caplog, endpoint):
    import hashlib
    import httpx
    import logging
    from applications.hidata_aiend.src.controller.provider_job_controller import ProviderJobRequest, run_provider_job
    from applications.hidata_aiend.src.provider.osprey import seedance25
    from applications.hidata_backend.hidata_common_backend.src.service import generation_provider_payload

    # Exercise the public handler, frozen task and internal job. Capture bytes after
    # HTTPX encoding, independently of the Python dict passed to the adapter.
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "test-service")
    monkeypatch.setenv("HISPEED_SEEDANCE_PRIMARY", "osprey")
    monkeypatch.setenv(seedance25.KEY, "test-channel")
    text = "红色纸船在湖面漂动"
    fields = dict(resolution="480p", duration=4, ratio="1:1", seed=0, generate_audio=False,
                  return_last_frame=True, watermark=False, priority=0,
                  execution_expires_after=3600, safety_identifier="test-only-tenant")
    if endpoint == BASE + "/generations":
        request = dict(model=d.MODEL_ID, prompt=text, parameters=fields)
    else:
        request = dict(model=d.MODEL_ID, content=[{"type": "text", "text": text + " --rs 720p --dur 5"}], **fields)
    response = seedance.external.post(endpoint, json=request, headers=seedance.headers)
    assert response.status_code in {200, 202}, response.text
    task = OpenGeneration.objects.get().task
    assert task.quoted_point == 308
    # Even if the generic capability filter drops keys, use this model's
    # validated, priced task snapshot for all seven native fields.
    monkeypatch.setattr(generation_provider_payload, "filter_model_parameters", lambda *_: {})
    payload = GenerateService._build_aiend_payload(task)
    captured = []

    def capture(self, request):
        captured.append(request)
        return httpx.Response(200, json={"id": "task_test"}, headers={
            "x-oneapi-request-id": "trace-123", "x-request-id": "req-456"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", capture)
    with caplog.at_level(logging.INFO, logger=seedance25.__name__):
        job = run_provider_job(ProviderJobRequest(family="video", model="dreamkey/" + d.CODE,
            action="submit", payload=payload), x_service_secret="test-service").data
    assert job["provider_state"]["seedance_channel"] == "osprey"
    sent, = captured
    assert sent.method == "POST" and str(sent.url) == "https://open.ospreyai.cn/doubao/api/v3/contents/generations/tasks"
    assert sent.headers["content-type"] == "application/json"
    assert int(sent.headers["content-length"]) == len(sent.content)
    body = json.loads(sent.content)
    assert body == dict(model=d.MODEL_ID, content=[{"type": "text", "text": text}], **fields,
                        output_format="mp4", service_tier="default", draft=False)
    assert body["generate_audio"] is False and body["watermark"] is False and body["return_last_frame"] is True
    assert type(body["seed"]) is type(body["priority"]) is int
    record, = [r for r in caplog.records if r.msg == "seedance_submit"]
    assert record.body_bytes == len(sent.content) and record.body_sha256 == hashlib.sha256(sent.content).hexdigest()
    assert record.body_fields == sorted(body)
    assert record.gateway_request_id == "trace-123" and record.http_request_id == "req-456"
    assert not any(s in str(vars(record)) for s in (text, "test-only-tenant", "test-channel"))


@pytest.mark.parametrize("suffix", ["--dur invalid", "--rs 480p --generate_audio false", "--return_last_frame true",
                                    "--seed 0", "--resolution=480p", "--ratio", "--resolution=",
                                    "--generate-audio false", "--aspect_ratio 1:1"])
def test_invalid_or_unsupported_generation_flags_require_json_before_reservation(seedance, suffix):
    text = "boat " + suffix
    for path, body in [(ARK, text_request(content=[{"type": "text", "text": text}], duration=4)),
                       (BASE + "/quotes", {"model": d.MODEL_ID, "prompt": text})]:
        response = seedance.external.post(path, json=body, headers=seedance.headers)
        assert response.status_code == 422 and "JSON" in response.text
    assert not seedance.sent and not OpenGeneration.objects.exists()


def test_ark_prior_task_replays_before_stricter_parameter_validation(seedance, monkeypatch):
    headers = {**seedance.headers, "Idempotency-Key": "existing-legacy-job"}
    body = text_request(content=[{"type": "text", "text": "boat --seed 0"}])
    with monkeypatch.context() as old:
        old.setattr(d, "prompt_options", lambda text, params: (text, params))
        original = seedance.external.post(ARK, json=body, headers=headers)
    assert original.status_code == 200
    replay = seedance.external.post(ARK, json=body, headers=headers)
    assert replay.json()["id"] == original.json()["id"] and len(seedance.sent) == 1
    assert seedance.external.post(ARK, json=body, headers=seedance.headers).status_code == 422
