"""Independent contract regressions for HS-TEST-2026-12-04-01, H-01..H-14.

Real disposable SQLite, API authorization/ownership, publications and versions;
only supplier/catalog transport and administrative audit side effects are stubbed.
"""
from copy import deepcopy
from uuid import uuid4

from cryptography.fernet import Fernet
from django.db import connections
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_compat import compat, BASE
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile, OpenGeneration, OpenModelPublication, OpenModelPublicationVersion
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service as runtime, open_platform_service as platform
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_contract import validate_input_schema
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.shared.providers.open_runtime_protocol import parameter_schema, compile_card, runtime_payload
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as admin


def bundle(names):
    return {"models": [{"id": name} for name in names], "logical": [],
        "cards": [{"name": name, "type": "image", "param_schema": {}} for name in names],
        "pricing": [{"name": name, "channel_groups": [{"user_price_rmb": "0.01"}]} for name in names]}


@pytest.fixture
def imports(environment, monkeypatch):
    monkeypatch.setenv("HIDATA_OPEN_MEDIA_MASTER_KEY", Fernet.generate_key().decode())
    state = {"bundle": bundle(["same-model"])}
    def fetch(action, payload):
        assert action == "catalog"  # None of these tests permits an inference/quote.
        assert payload["connection"]["encrypted_key"] != "**********"
        return deepcopy(state["bundle"])
    monkeypatch.setattr(runtime.aiend_client, "open_media", fetch)
    runtime.runtime_connection.cache_clear()
    def run(**overrides):
        return runtime.import_catalog(**{"base_url": "https://supplier.example.test", "api_key": "fixture-key", **overrides})
    return environment, state, run


@pytest.mark.parametrize("changes", [{"base_url": "https://other.example.test"}, {"api_key": "another-account"}])
def test_h01_other_supplier_or_account_never_replaces_or_disables_existing_name(imports, changes):
    _, state, run = imports
    run()
    original = OpenModelPublication.objects.values().get(public_id="same-model")
    state["bundle"] = bundle(["same-model", "fresh-model"])
    result = run(**changes)
    assert result["published"] == ["fresh-model"]
    assert result["blocked"][0]["code"] == "source_conflict"
    assert OpenModelPublication.objects.values().get(public_id="same-model") == original
    state["bundle"]["cards"] = []
    run(**changes)
    assert OpenModelPublication.objects.values().get(public_id="same-model") == original


def test_h02_removal_only_affects_matching_supplier_and_prefix_and_recovers(imports):
    _, state, run = imports
    run(prefix="a-")
    run(prefix="b-")
    run(prefix="other-", api_key="other-account")
    state["bundle"] = bundle([])
    result = run(prefix="a-")
    assert result["removed"] == result["disabled"] == ["a-same-model"]
    assert not OpenModelPublication.objects.get(public_id="a-same-model").enabled
    assert all(OpenModelPublication.objects.get(public_id=name).enabled for name in ["b-same-model", "other-same-model"])
    state["bundle"] = bundle(["same-model"])
    assert run(prefix="a-")["restored"] == ["a-same-model"]
    assert OpenModelPublicationVersion.objects.filter(publication__public_id="a-same-model").count() == 1


@pytest.mark.parametrize("settings", [{"sync_removed": False}, {"complete": False}])
def test_h02_partial_or_opt_out_catalog_does_not_auto_disable(imports, settings):
    _, state, run = imports
    run()
    state["bundle"] = {**bundle([]), **({"complete": False} if "complete" in settings else {})}
    result = run(**({"sync_removed": False} if "sync_removed" in settings else {}))
    assert result["removal_sync"] is False and not result["disabled"]
    assert OpenModelPublication.objects.get(public_id="same-model").enabled


def test_h02_malformed_snapshot_cannot_be_misread_as_empty_and_disable_all(imports):
    _, state, run = imports
    run()
    state["bundle"]["models"] = None
    with pytest.raises(BusinessException) as error: run()
    assert error.value.status_code == 503
    assert OpenModelPublication.objects.get(public_id="same-model").enabled


def test_h02_aiend_marks_pagination_and_incomplete_totals_before_sync(monkeypatch):
    from applications.hidata_aiend.src.controller import open_runtime_controller as engine
    from applications.hidata_aiend.src.controller.open_media_controller import ProbeRequest
    envelopes={"/v1/models":{"data":[{"id":"one"}]},"/v1/logical-models":{"models":[]},
        "/v1/skills/models":{"models":[{"name":"one"}]},"/v1/skills/pricing?status=active":{"models":[{"name":"one"}]}}
    monkeypatch.setattr(engine,"_request",lambda conn,method,path:deepcopy(envelopes[path]))
    request=ProbeRequest(connection={"base_url":"https://supplier.example.test","protocol":"token6688_v1",
        "task_type":"text_to_audio","upstream_model":"music","secret_ref":"HIDATA_OPEN_MEDIA_KEY_FIXTURE"})
    for metadata in ({"has_more":True},{"total":2},{"pagination":{"total_count":2}}):
        envelopes["/v1/models"]={"data":[{"id":"one"}],**metadata}
        assert engine.catalog(request).data["complete"] is False
    envelopes["/v1/models"]={"data":[{"id":"one"}],"total":1}
    assert engine.catalog(request).data["complete"] is True


def test_h03_only_automatic_disable_recovers_and_manual_off_stays_off(imports):
    _, state, run = imports
    run()
    original = deepcopy(state["bundle"])
    state["bundle"]["cards"] = []
    assert run()["disabled"] == ["same-model"]
    row = OpenModelPublication.objects.get(public_id="same-model")
    assert row.supplier_sync_state["auto_disabled"] is True and row.enabled is False
    state["bundle"] = original
    assert run()["restored"] == ["same-model"]
    row.refresh_from_db()
    assert row.enabled and row.supplier_sync_state == {}
    row.enabled = False
    row.save(update_fields=["enabled"])
    result = run()
    assert result["disabled"] == ["same-model"] and not result["unchanged"] and not result["restored"]
    row.refresh_from_db()
    assert not row.enabled
    # A changed price/contract must also respect the administrator's switch.
    state["bundle"]["pricing"][0]["channel_groups"][0]["user_price_rmb"] = "0.02"
    assert not run()["published"]
    row.refresh_from_db()
    assert not row.enabled and row.active_version == 2


def test_h03_disabled_connection_is_not_bypassed_by_a_new_import_revision(imports):
    _, state, run = imports
    run()
    row = OpenModelPublication.objects.get(public_id="same-model")
    OpenMediaConnection.objects.filter(pk=row.open_media_connection_id).update(enabled=False)
    state["bundle"]["pricing"][0]["channel_groups"][0]["user_price_rmb"] = "0.02"
    result = run()
    assert result["blocked"][0]["code"] == "administratively_disabled"
    assert not result["published"] and OpenMediaConnection.objects.count() == 1


@pytest.mark.parametrize("broken", ["bad-field", "bad-default", "unknown-type", "invalid-name"])
def test_h06_invalid_card_does_not_abort_other_models(imports, broken):
    _, state, run = imports
    state["bundle"] = bundle(["good-model", "broken-model"])
    if broken == "invalid-name":
        state["bundle"] = bundle(["good-model", "Bad-Model"])
    else:
        state["bundle"]["cards"][1]["param_schema"] = {
            "bad-field": {"bad field": {"type": "string"}},
            "bad-default": {"count": {"type": "int", "default": "not-a-number"}},
            "unknown-type": {"count": {"type": "executable-schema"}},
        }[broken]
    result = run()
    assert result["published"] == ["good-model"]
    assert len(result["blocked"]) == 1 and result["blocked"][0]["code"] == "invalid_contract"


def test_h06_existing_native_publication_is_skipped_not_overwritten(imports):
    env, state, run = imports
    state["bundle"] = bundle(["image-v1", "fresh-model"])
    result = run()
    assert result["published"] == ["fresh-model"]
    assert result["blocked"][0]["code"] == "source_conflict"
    env.publication.refresh_from_db()
    assert env.publication.model_id == env.model.pk and env.publication.open_image_connection_id == env.connection.pk


def test_h13_disabled_provider_rejects_without_false_success_or_writes(imports):
    _, _, run = imports
    AiProvider.objects.create(code="open_media_v1", name="Disabled", status=0)
    before = OpenModelPublication.objects.count()
    with pytest.raises(BusinessException) as error: run()
    assert error.value.status_code == 409
    assert OpenModelPublication.objects.count() == before and not OpenMediaConnection.objects.exists()


def native(env, task_type, media):
    provider, _ = AiProvider.objects.get_or_create(code="wavespeed", defaults={"name": "Fixture"})
    input_types = ["text", "image", "video", "audio"]
    model = AiModel.objects.create(code="doubao-seed-2-1-pro" if task_type == "text_to_text" else "fixture-"+task_type, name="Fixture", provider=provider,
        model_type=media, input_types=input_types, output_types=[media])
    return OpenModelPublication.objects.create(public_id="native-"+task_type, model=model, task_type=task_type,
        enabled=True, display_name="Fixture", parameters={}, defaults={})



def historical_text_task(env, row, key):
    """Seed a previously accepted task: new text requests are now external."""
    caller = platform.authenticate(key["secret"])
    task = GenerateTask.objects.create(task_id="legacy-" + uuid4().hex, user=env.user,
        model=row.model, task_type="text_to_text", prompt="private prompt", status="processing")
    link = OpenGeneration.objects.create(application_id=caller.app_id, key_id=caller.key_id,
        task=task, public_model=row.public_id, source="api")
    from applications.hidata_backend.hidata_common_backend.src.service.open_webhook_service import reserve
    reserve(link)
    return task


def owned_file(env, path, kind, size=10):
    suffix = {"image":".png", "audio":".mp3", "video":".mp4"}[kind]
    record = File.objects.create(user=env.user, file_name="input", original_name="input", file_type=kind, status=1,
        file_ext=suffix, mime_type={"image":"image/png", "audio":"audio/mpeg", "video":"video/mp4"}[kind], file_size=size,
        storage_path=f"hidata_ai/users/{env.user.pk}/{kind}s/"+"b"*32+suffix)
    OpenApplicationFile.objects.create(file=record, application_id=path.rsplit("/",1)[-1])
    return record


@pytest.mark.parametrize("task,media,role,kind", [
    ("text_to_audio","audio","reference_audio","audio"),
    ("text_to_text","text","reference_image","image"),
    ("video_to_video","video","input_video","video"),
])
def test_h04_native_public_file_contract_and_real_submission(environment, task, media, role, kind):
    env = environment
    row = native(env, task, media)
    path, key = make_app(env, "files")
    info = env.external.get("/api/open/v1/models/"+row.public_id, headers=auth(key)).json()
    assert any(item["role"] == role and item["type"] == kind for item in info["file_inputs"]["roles"])
    if task == "video_to_video":
        assert info["file_inputs"]["min_files"] >= 1
        assert info["file_inputs"]["required_groups"] == [["input_video", "reference_video"]]
    file = owned_file(env,path,kind)
    response = env.external.post("/api/open/v1/generations", json={"model":row.public_id,"prompt":"hello",
        "input_files":[{"file_id":file.pk,"role":role}]}, headers=auth(key))
    if task == "text_to_text":
        assert response.status_code == 422 and response.json()["error"]["code"] == "text_models_external"
        assert GenerateTask.objects.count() == PointTransaction.objects.count() == 0
    else:
        assert response.status_code == 202, response.text


def test_h04_text_model_without_implemented_image_forwarding_does_not_advertise_it(environment):
    env=environment
    row=native(env,"text_to_text","text")
    row.model.code="plain-text-adapter"
    row.model.save(update_fields=["code"])
    path,key=make_app(env,"text-only")
    rules=env.external.get("/api/open/v1/models/"+row.public_id,headers=auth(key)).json()["file_inputs"]
    assert rules["max_files"]==0 and rules["roles"]==[]
    file=owned_file(env,path,"image")
    response=env.external.post("/api/open/v1/generations",json={"model":row.public_id,"prompt":"hello",
        "input_files":[{"file_id":file.pk,"role":"reference_image"}]},headers=auth(key))
    assert response.status_code==422 and not GenerateTask.objects.exists()


def test_h07_cold_catalog_query_count_is_bounded_for_162_models_and_acl_is_live(environment):
    env = environment
    runtime.runtime_connection.cache_clear()
    with CaptureQueriesContext(connections["default"]) as small:
        assert len(platform.models(env.user.pk)["items"]) == 1
    provider = AiProvider.objects.create(code="wavespeed", name="Fixture")
    for index in range(161):
        model = AiModel.objects.create(code=f"bulk-{index}",name="Model",provider=provider,model_type="image",input_types=["text"],output_types=["image"])
        OpenModelPublication.objects.create(public_id=f"bulk-{index}",model=model,display_name="Model",enabled=True)
    with CaptureQueriesContext(connections["default"]) as large:
        assert len(platform.models(env.user.pk)["items"]) == 162
    assert len(large) <= 4 and len(large) <= len(small)+1, len(large)
    SystemConfig.objects.create(config_key=access_key("bulk-0"),config_value={"allowed_user_ids":[env.user.pk+10]})
    assert "bulk-0" not in {item["id"] for item in platform.models(env.user.pk)["items"]}
    assert platform.model(env.user.pk+10,"bulk-0")["id"] == "bulk-0"
    SystemConfig.objects.filter(config_key=access_key("bulk-0")).update(config_value={})
    assert "bulk-0" in {item["id"] for item in platform.models(env.user.pk)["items"]}
    env.connection.enabled = False
    env.connection.save(update_fields=["enabled"])
    assert "image-v1" not in {item["id"] for item in platform.models(env.user.pk)["items"]}


def test_h07_runtime_connections_are_also_batched_on_a_cold_cache(imports):
    env,state,run=imports
    state["bundle"]=bundle([f"runtime-{index}" for index in range(162)])
    run()
    runtime.runtime_connection.cache_clear()
    with CaptureQueriesContext(connections["default"]) as queries:
        items=platform.models(env.user.pk)["items"]
    assert len(items)==163 and len(queries)<=4, len(queries)


@pytest.mark.parametrize("kind,value,expected", [("number",1,"number"),("float",0.5,"number"),
    ("integer",1,"integer"),("boolean",True,"boolean"),
    ("array",[0.5],"array"),("object",{"weight":0.5},"object")])
def test_h08_numeric_and_structured_defaults_roundtrip(kind, value, expected):
    spec = {"type":kind,"default":value}
    if kind == "array": spec["items"] = {"type":"number"}
    if kind == "object": spec["properties"] = {"weight":{"type":"float"}}
    compiled = compile_card({"name":"fixture","type":"image","params":[{"name":"count",**spec}]})
    schema = validate_input_schema(compiled["input_schema"],{},compiled["defaults"],compiled["task_type"])
    assert schema["properties"]["count"]["type"] == expected
    assert runtime_payload(compiled,"fixture","hello",compiled["defaults"],[])["params"]["count"] == value


@pytest.mark.parametrize("kind", ["number","float","integer"])
def test_h08_numeric_bounds_are_retained(kind):
    spec = parameter_schema({"type":kind,"min":0,"max":2})
    assert spec["minimum"] == 0 and spec["maximum"] == 2


@pytest.mark.parametrize("kind", ["unknown","python","url-template"])
def test_h08_unknown_types_are_explicitly_rejected(kind):
    with pytest.raises(ValueError): parameter_schema({"type":kind})


@pytest.mark.parametrize("content", ["hello from text", '{"data":[{"embedding":[0.1,0.2]}]}', '{"results":[{"index":1}]}'])
def test_h05_compat_historical_results_keep_text_and_structured_content_and_charge(compat, content):
    env,client,key = compat
    row = native(env,"text_to_text","text")
    task = historical_text_task(env, row, key)
    task.status,task.finished_at,task.cost_point="success",timezone.now(),7
    task.save(update_fields=["status","finished_at","cost_point"])
    GenerateTaskOutput.objects.create(task=task,user=env.user,output_type="text",content=content)
    result = client.get(BASE+"/predictions/"+task.task_id+"/result",headers=auth(key)).json()["data"]
    assert result["outputs"] == [] and result["text_outputs"] == [{"content":content}]
    assert result["charged_points"] == 7


def test_native_then_compat_replay_keeps_original_task_and_single_freeze(compat):
    env,client,key=compat
    headers={**auth(key),"Idempotency-Key":"cross-protocol-business-order"}
    first=env.external.post("/api/open/v1/generations",json={"model":"image-v1","prompt":"hello"},headers=headers)
    assert first.status_code==202,first.text
    replay=client.post(BASE+"/hispeed/image-v1",json={"prompt":"hello"},headers=headers)
    assert replay.status_code==200,replay.text
    assert replay.json()["data"]["id"]==first.json()["task_id"]
    assert GenerateTask.objects.count()==PointTransaction.objects.count()==1


@pytest.mark.parametrize("name,mime", [("readme.pdf","application/pdf"),("readme.txt","text/plain")])
def test_h09_unsupported_upload_type_is_415_without_storage_side_effect(environment, name, mime):
    from applications.hidata_backend.hidata_common_backend.src.service.open_upload_service import create_upload
    env = environment
    path,_ = make_app(env,"uploads")
    with pytest.raises(platform.OpenError) as error:
        create_upload(platform.owned_app(env.user.pk,path.rsplit("/",1)[-1]),name,10,mime)
    assert error.value.status == 415 and error.value.code == "unsupported_media_type"
    assert not File.objects.exists()


def test_h10_type_reason_is_actionable_only_after_app_ownership_check(environment):
    env=environment
    row = native(env,"video_to_video","video")
    path,key=make_app(env,"inputs")
    _,other=make_app(env,"other")
    file = owned_file(env,path,"audio")
    body={"model":row.public_id,"prompt":"hello","input_files":[{"file_id":file.pk,"role":"input_video"}]}
    response=env.external.post("/api/open/v1/generations",json=body,headers=auth(key))
    assert response.status_code == 422,response.text
    error=response.json()["error"]
    assert error["code"] == "invalid_file_type" and "video" in error["message"]
    assert error["details"] == {"field":"input_files[0]","file_id":file.pk,"role":"input_video","expected_type":"video","actual_type":"audio"}
    hidden=env.external.post("/api/open/v1/generations",json=body,headers=auth(other))
    assert hidden.status_code == 404 and "details" not in hidden.json()["error"]
    assert not GenerateTask.objects.exists()


def test_h10_supplier_max_bytes_reason_is_retained_without_running_quote(imports):
    env,state,run=imports
    state["bundle"]["cards"][0]["param_schema"]={"image":{"type":"upload","max_bytes":5}}
    run()
    path,key=make_app(env,"size")
    file=owned_file(env,path,"image",size=6)
    response=env.external.post("/api/open/v1/generations",json={"model":"same-model","prompt":"hello",
        "input_files":[{"file_id":file.pk,"role":"supplier_image"}]},headers=auth(key))
    assert response.status_code == 413,response.text
    assert response.json()["error"]["details"]["max_bytes"] == 5
    assert not GenerateTask.objects.exists()


@pytest.fixture
def management(environment,monkeypatch):
    app=FastAPI();app.include_router(admin.router)
    app.add_exception_handler(BusinessException,business_exception_handler)
    monkeypatch.setattr(admin,"audit",lambda *_:None)
    with TestClient(app) as client:
        yield environment,app,client


def test_h11_image_disable_requires_admin_and_enable_probes_before_save(management,monkeypatch):
    env,app,client=management
    url=f"/api/admin/open-platform/connections/{env.connection.pk}"
    assert client.patch(url,json={"enabled":False}).status_code == 401
    from types import SimpleNamespace
    app.dependency_overrides[admin.ADMIN_REQUIRED.dependency]=lambda:SimpleNamespace(user_id=7)
    assert client.patch(url,json={"enabled":False}).json()["data"]["enabled"] is False
    env.connection.refresh_from_db();assert not env.connection.enabled
    assert not platform.models(env.user.pk)["items"]
    def failed(_): raise BusinessException("probe failed",422)
    monkeypatch.setattr(admin.connections,"probe_connection",failed)
    assert client.patch(url,json={"enabled":True}).status_code == 422
    env.connection.refresh_from_db();assert not env.connection.enabled
    monkeypatch.setattr(admin.connections,"probe_connection",lambda row:{"ok":row.enabled})
    assert client.patch(url,json={"enabled":True}).json()["data"]["enabled"] is True
    assert platform.models(env.user.pk)["items"][0]["id"] == "image-v1"


def test_h03_manual_admin_disable_clears_automatic_recovery_marker(management):
    env,app,client=management
    from types import SimpleNamespace
    app.dependency_overrides[admin.ADMIN_REQUIRED.dependency]=lambda:SimpleNamespace(user_id=7)
    env.publication.supplier_sync_state={"auto_disabled":True,"connection_id":str(env.connection.pk)}
    env.publication.save(update_fields=["supplier_sync_state"])
    result=client.patch("/api/admin/open-platform/models/image-v1",json={"enabled":False})
    assert result.status_code == 200,result.text
    env.publication.refresh_from_db()
    assert not env.publication.enabled and env.publication.supplier_sync_state == {}
