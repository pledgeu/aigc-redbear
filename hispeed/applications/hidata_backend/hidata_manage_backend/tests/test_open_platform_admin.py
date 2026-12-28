"""Publications and credentials only change through authenticated admin routes."""
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as controller
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler


@pytest.fixture
def admin_api(monkeypatch):
    app = FastAPI()
    app.include_router(controller.router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    monkeypatch.setattr(controller, 'audit', Mock())
    monkeypatch.setattr(controller.operations, 'hidden_models', lambda: [])
    monkeypatch.setattr(controller.versions, 'active_snapshot', lambda _: {})
    monkeypatch.setattr(controller.versions, 'record_initial', Mock())
    monkeypatch.setattr(controller.transaction, 'atomic', nullcontext)
    return app


def authorize(app):
    app.dependency_overrides[controller.ADMIN_REQUIRED.dependency] = lambda: SimpleNamespace(user_id=7, account='qa', username='QA', role='admin')


@pytest.mark.parametrize('method,path,body', [
    ('GET', '/connections', None), ('POST', '/connections', {'label':'a','base_url':'https://example.test/v1','upstream_model':'image','secret_ref':'HIDATA_OPEN_IMAGE_KEY_QA'}),
    ('GET', '/models', None), ('PATCH','/models/image-v1', {'enabled':False}),
])
def test_every_endpoint_requires_admin(admin_api, method, path, body):
    with TestClient(admin_api) as client:
        assert client.request(method, '/api/admin/open-platform'+path, json=body).status_code == 401


def test_credentials_not_present_in_audit_or_response(admin_api, monkeypatch):
    authorize(admin_api)
    connection = SimpleNamespace(id=uuid4())
    save = Mock(return_value=connection)
    monkeypatch.setattr(controller.connections, 'create_connection', save)
    monkeypatch.setattr(controller.connections, 'connection_view', lambda _: {'id':str(connection.id),'credential_type':'encrypted'})
    with TestClient(admin_api) as client:
        r = client.post('/api/admin/open-platform/connections', json={'label':'QA','base_url':'https://example.test/v1','upstream_model':'image','api_key':'test-secret-never-expose'})
    assert r.status_code == 201, r.text
    assert 'test-secret-never-expose' not in r.text
    assert 'test-secret-never-expose' not in str(controller.audit.call_args)
    assert save.call_args.kwargs['api_key'] == 'test-secret-never-expose'


def test_invalid_parameter_schema_rejected_before_saving(admin_api, monkeypatch):
    authorize(admin_api)
    create = Mock()
    monkeypatch.setattr(controller.OpenModelPublication, 'objects', SimpleNamespace(create=create))
    with TestClient(admin_api) as client:
        r = client.post('/api/admin/open-platform/models', json={'public_id':'image-v1','display_name':'QA','connection_id':str(uuid4()),'provider_cost_cny':'0.01','defaults':{'endpoint':'https://example.test'},'parameters':{}})
    assert r.status_code == 422, r.text
    create.assert_not_called()


def test_existing_public_id_cannot_be_overwritten(admin_api, monkeypatch):
    authorize(admin_api)
    monkeypatch.setattr(controller.OpenModelPublication, 'objects', SimpleNamespace(filter=lambda **_: SimpleNamespace(exists=lambda:True)))
    with TestClient(admin_api) as client:
        r = client.post('/api/admin/open-platform/models', json={'public_id':'image-v1','display_name':'QA','connection_id':str(uuid4()),'provider_cost_cny':'0.01'})
    assert r.status_code == 409, r.text


def test_connection_is_probed_before_model_and_publication_creation(admin_api, monkeypatch):
    authorize(admin_api)
    manager = Mock()
    manager.filter.return_value.exists.return_value = False
    monkeypatch.setattr(controller.OpenModelPublication, 'objects', manager)
    monkeypatch.setattr(controller.connections, 'get_connection', lambda _: SimpleNamespace(id=uuid4()))
    def fail(_):
        raise BusinessException('连接检查失败', 422)
    monkeypatch.setattr(controller.connections, 'probe_connection', fail)
    with TestClient(admin_api) as client:
        r = client.post('/api/admin/open-platform/models', json={'public_id':'image-v1','display_name':'QA','connection_id':str(uuid4()),'provider_cost_cny':'0.01'})
    assert r.status_code == 422, r.text
    manager.create.assert_not_called()


def test_publish_connection_pins_source_and_emits_safe_view(admin_api, monkeypatch):
    authorize(admin_api)
    conn = SimpleNamespace(id=uuid4())
    model = SimpleNamespace(code='openimg-test')
    row = SimpleNamespace(public_id='image-v1',display_name='Image',description='',model=model,enabled=True,defaults={},parameters={},open_image_connection_id=conn.id,created_at=datetime.now(UTC))
    publications = Mock()
    publications.filter.return_value.exists.return_value = False
    publications.create.return_value = row
    monkeypatch.setattr(controller.OpenModelPublication, 'objects', publications)
    monkeypatch.setattr(controller.connections, 'get_connection', lambda _: conn)
    monkeypatch.setattr(controller.connections, 'probe_connection', lambda _: {'ok':True})
    monkeypatch.setattr(controller.AiProvider, 'objects', SimpleNamespace(get_or_create=lambda **_: (SimpleNamespace(status=1),True)))
    monkeypatch.setattr(controller.AiModel, 'objects', SimpleNamespace(create=lambda **_:model))
    with TestClient(admin_api) as client:
        r = client.post('/api/admin/open-platform/models', json={'public_id':'image-v1','display_name':'Image','connection_id':str(conn.id),'provider_cost_cny':'0.01'})
    assert r.status_code == 201, r.text
    assert r.json()['data']['connection_id'] == str(conn.id)
    assert publications.create.call_args.kwargs['open_image_connection_id'] == conn.id
    assert 'api_key' not in r.text and 'secret_ref' not in r.text


def test_connection_list_does_not_encode_orm_credentials(admin_api, monkeypatch):
    authorize(admin_api)
    row = SimpleNamespace(id=uuid4(), encrypted_key='private-ciphertext',secret_ref='HIDATA_OPEN_IMAGE_KEY_PRIVATE')
    monkeypatch.setattr(controller.connections, 'list_connections', lambda: [row])
    monkeypatch.setattr(controller.connections, 'connection_view', lambda c: {'id':str(c.id),'credential_type':'encrypted_key'})
    with TestClient(admin_api) as client:
        r = client.get('/api/admin/open-platform/connections')
    assert r.status_code == 200, r.text
    assert r.json()['data']['items'][0]['id'] == str(row.id)
    assert row.encrypted_key not in r.text and row.secret_ref not in r.text


def test_publication_cannot_be_enabled_with_disabled_connection(admin_api, monkeypatch):
    authorize(admin_api)
    save = Mock()
    row = SimpleNamespace(model=SimpleNamespace(status=1,provider=SimpleNamespace(status=1)),open_image_connection_id=uuid4(), save=save)
    manager = Mock()
    manager.select_related.return_value.filter.return_value.first.return_value = row
    monkeypatch.setattr(controller.OpenModelPublication, 'objects', manager)
    monkeypatch.setattr(controller.connections, 'get_connection', lambda _:SimpleNamespace(enabled=False))
    with TestClient(admin_api) as client:
        r = client.patch('/api/admin/open-platform/models/image-v1', json={'enabled':True})
    assert r.status_code == 409, r.text
    save.assert_not_called()


def registered_model(code, provider, modality, **params):
    rule = ({"strategy": "provider_quote"} if provider.startswith("token6688")
            else {"strategy": "fixed", "price": "0.01"})
    return SimpleNamespace(code=code, name=code, status=1, provider=SimpleNamespace(code=provider, status=1),
                           model_type=modality, input_types=["text", "image"], output_types=[modality],
                           default_params=params, pricing_config={"currency": "CNY", "quote_rule": rule, "settlement_rule": rule})


def configured_catalog(monkeypatch, model, modes):
    catalog = controller.catalog
    records = Mock()
    records.filter.return_value.first.return_value = model
    monkeypatch.setattr(catalog, "registered_models", lambda: records)
    describe = Mock(return_value={"items": [{"provider": model.provider.code, "model": model.code,
                                              "modality": model.model_type, "task_types": modes}]})
    monkeypatch.setattr(catalog.aiend_client, "describe_models", describe)
    return records, describe


def test_candidate_operations_expose_only_usable_parameters_and_filter_secret_defaults(admin_api, monkeypatch):
    model = registered_model("vidu-q3-pro-i2v", "alibailian", "video", duration=6, endpoint="internal", api_key="secret")
    _, inspect = configured_catalog(monkeypatch, model, ["image_to_video", "text_to_video"])
    dynamic = registered_model("openimg-private", "openai_images_v1", "image")
    bad_pricing = registered_model("unpriced", "test", "video")
    bad_pricing.pricing_config = {}
    monkeypatch.setattr(controller.catalog, "registered_models", lambda: [model, dynamic, bad_pricing])
    with TestClient(admin_api) as client:
        assert client.get("/api/admin/open-platform/eligible-models").status_code == 401
        authorize(admin_api)
        response = client.get("/api/admin/open-platform/eligible-models")
    assert response.status_code == 200, response.text
    item, = response.json()["data"]["items"]
    assert item["task_type"] == "image_to_video" and item["defaults"] == {"duration": 6, "resolution": "720p"}
    assert "ratio" not in item["parameters"] and item["parameters"]["duration"]["enum"] == list(range(1, 17))
    assert not {"endpoint", "secret", "api_key", "provider_options"}.intersection(item["parameters"])
    assert "secret" not in response.text and "internal" not in response.text
    inspect.assert_called_once_with([{"model": model.code, "provider": "alibailian", "modality": "video"}])


def test_publish_registered_tts_reuses_cost_and_pins_system_voice(admin_api, monkeypatch):
    authorize(admin_api)
    model = registered_model("doubao-seed-tts-2-0", "huoshanfangzhou", "audio")
    _, inspect = configured_catalog(monkeypatch, model, ["text_to_audio"])
    publications = Mock()
    publications.filter.return_value.exists.return_value = False
    publications.create.side_effect = lambda **kwargs: SimpleNamespace(**kwargs, created_at=datetime.now(UTC))
    monkeypatch.setattr(controller.OpenModelPublication, "objects", publications)
    # Registered publication never creates an internal connector model or modifies its tariff.
    monkeypatch.setattr(controller.AiModel, "objects", None)
    route = "/api/admin/open-platform/models"
    body = {"public_id": "voice-v1", "display_name": "语音", "model_code": model.code, "task_type": "text_to_audio"}
    voice = controller.catalog.SYSTEM_VOICES[0]
    defaults = {"speaker": voice}
    rules = {"speaker": {"type": "string", "enum": [voice]}, "sample_rate": {"type": "integer", "enum": [24000]}}
    with TestClient(admin_api) as client:
        assert client.post(route, json=body).status_code == 422
        assert client.post(route, json={**body, "provider_cost_cny": "0.01"}).status_code == 422
        assert client.post(route, json={**body, "connection_id": str(uuid4())}).status_code == 422
        assert client.post(route, json={**body, "parameters": rules, "defaults": {"speaker":"S_private"}}).status_code == 422
        assert client.post(route, json={**body, "parameters": {**rules, "sample_rate": {"type":"integer","enum":[44100]}},
                                        "defaults": defaults}).status_code == 422
        assert client.post(route, json={**body, "parameters": {**rules, "speed": {"type":"number"}},
                                        "defaults": defaults}).status_code == 422
        assert client.post(route, json={**body, "parameters": {**rules, "provider_options": {"type":"string"}},
                                        "defaults": defaults}).status_code == 422
        response = client.post(route, json={**body, "parameters": rules, "defaults": defaults})
    assert response.status_code == 201, response.text
    actual = publications.create.call_args.kwargs
    assert actual["model"] is model and actual["open_image_connection_id"] is None
    assert actual["defaults"] == {"speaker": voice, "output_format": "mp3"} and actual["task_type"] == "text_to_audio"
    assert response.json()["data"]["task_type"] == "text_to_audio"
    assert "provider_cost_cny" not in actual and publications.create.call_count == 1
    assert inspect.called


def test_cleanly_reject_dynamic_bypass_unready_and_offline_registry(admin_api, monkeypatch):
    authorize(admin_api)
    dynamic = registered_model("openimg-no-alias", "openai_images_v1", "image")
    _, inspect = configured_catalog(monkeypatch, dynamic, ["text_to_image"])
    publications = Mock()
    publications.filter.return_value.exists.return_value = False
    monkeypatch.setattr(controller.OpenModelPublication, "objects", publications)
    route = "/api/admin/open-platform/models"
    body = {"public_id": "public-v1", "display_name": "示例", "model_code": dynamic.code}
    with TestClient(admin_api) as client:
        assert client.post(route, json=body).status_code == 422
        inspect.assert_not_called()
        model = registered_model("magi-2", "token6688", "video")
        _, inspect = configured_catalog(monkeypatch, model, [])
        body.update(model_code=model.code, task_type="text_to_video")
        assert client.post(route, json=body).status_code == 422
        inspect.side_effect = controller.catalog.AiendClientError("upstream-private")
        response = client.post(route, json=body)
        assert response.status_code == 503 and "upstream-private" not in response.text
    publications.create.assert_not_called()


def test_suno_schema_respects_music_mode_and_tts_cannot_publish_as_music(monkeypatch):
    model = registered_model("suno-music", "token6688_audio", "audio")
    configured_catalog(monkeypatch, model, ["text_to_audio"])
    row, = controller.catalog.eligible_operations([model])
    rules = row["parameters"]
    assert set(rules) == {"lyrics", "music_title", "music_mode", "music_style", "vocal_gender"}
    assert rules["music_mode"]["enum"] == ["song", "instrumental"]
    with pytest.raises(BusinessException):
        controller.catalog.registered_contract(model, "text_to_audio", rules,
                                               {"music_mode": "instrumental", "lyrics": "歌词"})
    actual, defaults = controller.catalog.registered_contract(model, "text_to_audio", rules, {"music_mode": "song"})
    assert actual == rules and defaults == {"music_mode": "song"}


@pytest.mark.parametrize("code,provider,task", [
    ("magi-2", "token6688", "image_to_video"), ("token6688-viduq4", "token6688_video", "image_to_video"),
    ("token6688-seedance-2-5-special", "token6688_video", "text_to_video"),
    ("token6688-kling-v4", "token6688_video", "image_to_video"),
    ("token6688-seedance-2-5-special", "token6688_video", "image_to_video"),
])
def test_minimal_video_publication_has_priced_defaults_accepted_by_supplier_builder(monkeypatch, code, provider, task):
    model = registered_model(code, provider, "video")
    configured_catalog(monkeypatch, model, [task])
    row, = controller.catalog.eligible_operations([model])
    rules, defaults = controller.catalog.registered_contract(model, task, {}, {})
    assert row["defaults"] == defaults
    assert all(rules[key]["enum"] == [defaults[key]] for key in ("resolution", "duration"))
    assert defaults["duration"] > 0 and defaults["resolution"]


def test_magi_with_stale_fixed_tariff_cannot_be_published(monkeypatch):
    model = registered_model("magi-2", "token6688", "video")
    model.pricing_config["quote_rule"] = {"strategy": "fixed", "price": "0.1"}
    _, inspect = configured_catalog(monkeypatch, model, ["text_to_video"])
    assert controller.catalog.eligible_operations([model]) == []
    inspect.assert_not_called()
