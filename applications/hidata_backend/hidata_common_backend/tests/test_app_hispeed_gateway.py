"""HiSpeed catalog contract tests. No live database, secrets, or paid submissions."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import (
    hispeed_gateway as gateway, model_access_service as access, module_pricing_service as sales,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_manage_backend.src.service.ai_config_service import AiConfigManageService
from applications.hidata_backend.shared.providers import hispeed


def model_for(kind):
    identifier = hispeed.MODEL_ID if kind == "video" else "sample-" + kind
    model = hispeed.catalog_model({
        "id": identifier, "modality": kind, "task_type": "text_to_" + kind,
        "defaults": {}, "parameters": {"aspect_ratio": {"type": "string", "enum": ["1:1", "16:9"]}},
        "file_inputs": {"min_files": 0, "max_files": 1, "roles": [
            {"role": "supplier_images", "type": "image", "max_count": 1, "required": False, "max_bytes": 123},
        ]},
    })
    return SimpleNamespace(**model, provider=SimpleNamespace(code="hispeed"))


def test_no_fallback_or_static_reactivation(app_mode):
    assert access.model_family("seedance2.5") == (None, 0)
    assert access.select_fallback_model(1, "doubao-seedance-2-0", []) is None
    with pytest.raises(BusinessException, match="当前"):
        access.select_generation_model(1, "doubao-seedance-2-0")
    with pytest.raises(BusinessException):
        access.family_routes("seedance2.5")
    with pytest.raises(BusinessException, match="当前"):
        AiConfigManageService.save_provider("another", name="old", provider_type="api", config={})


@pytest.mark.parametrize("kind", ["text", "image", "video", "audio"])
def test_quote_submit_poll_settle_one_provider(kind, monkeypatch, app_mode):
    model = model_for(kind)
    public_id = model.pricing_config["hispeed"]["id"]
    monkeypatch.setattr(access, "select_generation_model", lambda *_: model)
    monkeypatch.setattr(sales, "read_tariff", lambda *_: None)
    policy = GlobalPricingPolicySchema(point_value_cny="0.01", target_margin_rate="0.5", usd_cny_rate="7")
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: policy)
    frozen = {"model": public_id, "prompt": "test", "parameters": {"aspect_ratio": "16:9"},
              "input_files": [], "max_points": 37}
    call = Mock(return_value={"request": frozen, "quoted_points": 37})
    monkeypatch.setattr(gateway.aiend_client, "hispeed", call)
    data = GenerateTaskCreateSchema(model_code=model.code, prompt="test", task_type="text_to_" + kind,
                                    params={"ratio": "16:9", "fps": 24, "canvas_context": {"node_id": "x"}})
    _, _, _, quote = GenerateService._prepare_generation_request(1, data)
    assert quote.point == 37
    assert quote.pricing_snapshot["hispeed_request"] == frozen
    call.assert_called_once_with("quote", {"model": public_id, "prompt": "test",
                                           "parameters": frozen["parameters"], "inputs": []})
    with pytest.raises(BusinessException, match="重新确认"):
        GenerateService._lock_pricing_quote(quote, SimpleNamespace(quoted_point=36))

    task = SimpleNamespace(task_id="GTlocal", model=model, pricing_snapshot=quote.pricing_snapshot)
    route = {"model_code": model.code, "provider_code": "hispeed"}
    result = {"provider_task_id": "GTremote", "provider_name": "hispeed", "model": public_id,
              "usage": {"provider_cost_cny": "0.13", "charged_points": 13}}
    job = Mock(side_effect=[
        {"state": "submitted", "provider_task_id": "GTremote", "provider_state": {"max_points": 37}},
        {"state": "completed", "provider_task_id": "GTremote", "result": result},
    ])
    monkeypatch.setattr(gateway.aiend_client, "provider_job", job)
    checkpoint = Mock()
    assert gateway.advance(task, route, {}, checkpoint) is None
    saved = checkpoint.call_args.args[0]
    assert gateway.advance(task, route, saved, checkpoint) == result
    submission, poll = (item.args[0] for item in job.call_args_list)
    assert submission["action"] == "submit" and submission["family"] == kind
    assert submission["model"] == poll["model"] == "hispeed/" + public_id
    assert submission["payload"] == {"task_no": "GTlocal", "request": frozen}
    assert poll["action"] == "poll" and poll["provider_task_id"] == "GTremote" and not poll["payload"]
    assert PricingService.calculate_settlement(quote.pricing_snapshot, result).point == 13


def test_media_refresh_is_poll_only_and_checks_original_receipt(monkeypatch):
    model = model_for("image")
    task = SimpleNamespace(id=2, user_id=3, model=model, pricing_snapshot={
        "hispeed_request": {"model": "sample-image", "max_points": 18}})
    old = {"provider_task_id": "GTremote", "provider_name": "hispeed", "model": "sample-image",
           "usage": {"charged_points": 17}, "images": [{"url": "expired"}]}
    task.result_summary = {"_provider_job": {"phase": "completed", "provider_task_id": "GTremote",
                                             "route": {"provider_code": "hispeed"}, "result": old}}
    fresh = {**old, "images": [{"url": "new-ticket"}]}
    call = Mock(return_value={"state": "completed", "provider_task_id": "GTremote", "result": fresh})
    monkeypatch.setattr(gateway.aiend_client, "provider_job", call)
    assert GenerateService._advance_routed_generation(task) == fresh
    assert call.call_args.args[0]["action"] == "poll"
    fresh["usage"] = {"charged_points": 18}
    with pytest.raises(BusinessException, match="刷新失败"):
        GenerateService._advance_routed_generation(task)


def test_only_authorized_media_and_published_parameters(monkeypatch):
    metadata = model_for("image").pricing_config["hispeed"]
    metadata["parameters"].update({"mode": {"enum": ["text-to-image", "image-edit"]}, "voice": {}})
    snapshot = {"file_type": "image", "file_size": 123, "role": "reference_image",
                "public_url": "https://assets.example/file.jpg?ticket=private"}
    params = {"voice": "chosen", "speaker": "old", "ratio": "1:1", "aspect_ratio": "16:9",
              "callback_url": "https://other.invalid", "mode": "text-to-image"}
    upstream = gateway.parameters(metadata, params, [snapshot], explicit=("voice", "aspect_ratio"))
    assert upstream == {"mode": "image-edit", "aspect_ratio": "16:9", "voice": "chosen"}
    assert gateway._inputs(metadata, [snapshot])[0]["role"] == "supplier_images"
    with pytest.raises(BusinessException, match="大小"):
        gateway._inputs(metadata, [{**snapshot, "file_size": 124}])
    with pytest.raises(BusinessException):
        gateway._inputs(metadata, [{**snapshot, "public_url": "asset://old"}])
    monkeypatch.setattr(gateway.aiend_client, "hispeed", Mock(return_value={"quoted_points": 22, "request": {}}))
    with pytest.raises(BusinessException, match="回执无效"):
        gateway.quote(metadata, params, [snapshot], "test")


def test_refresh_lock_and_transport_failure_do_not_revoke_access(monkeypatch):
    redis = Mock()
    redis.acquire_lock.return_value = "token"
    monkeypatch.setattr(gateway, "redis_util", redis)
    monkeypatch.setattr(gateway.aiend_client, "hispeed", Mock(side_effect=AiendClientError("timeout", "timeout", 504)))
    sync = Mock()
    monkeypatch.setattr(gateway, "sync_catalog", sync)
    with pytest.raises(BusinessException, match="timeout"):
        gateway.refresh_catalog()
    redis.release_lock.assert_called_once_with(gateway._CATALOG_LOCK, "token")
    redis.acquire_lock.return_value = None
    with pytest.raises(BusinessException, match="正在同步"):
        gateway.refresh_catalog()
    sync.assert_not_called()


def test_native_chat_dispatch_and_attachment_contract(monkeypatch):
    metadata = model_for("text").pricing_config["hispeed"]
    metadata["parameters"]["messages"] = {"type": "array"}
    calls = []

    def respond(action, body):
        calls.append(body)
        assert action == "quote"
        return {"quoted_points": 1, "request": {
            "model": body["model"], "parameters": body["parameters"], "prompt": body["prompt"],
            "input_files": [{"role": i["role"], "file_id": 3} for i in body["inputs"]], "max_points": 1,
        }}

    monkeypatch.setattr(gateway.aiend_client, "hispeed", respond)
    params = {"system_prompt": "be brief"}
    gateway.quote(metadata, params, [], "hello")
    assert calls[-1]["prompt"] == "hello"
    assert calls[-1]["parameters"]["messages"] == [
        {"role": "system", "content": "be brief"}, {"role": "user", "content": "hello"}]
    conversation = [{"role": "user", "content": "original"}]
    gateway.quote(metadata, {"messages": conversation}, [], "hello")
    assert calls[-1]["parameters"]["messages"] == conversation
    files = [{"file_type": "image", "role": "reference_image", "public_url": "https://example.com/a.jpg"}]
    gateway.quote(metadata, params, files, "hello")
    assert "messages" not in calls[-1]["parameters"] and calls[-1]["prompt"] == "be brief\n\nhello"
    with pytest.raises(BusinessException, match="消息列表"):
        gateway.quote(metadata, {"messages": conversation}, files, "hello")
    assert len(calls) == 3


def test_legacy_size_is_translated_using_each_image_model_schema():
    item = model_for("image").pricing_config["hispeed"]
    item["parameters"] = {
        "size": {"enum": ["1:1", "16:9"], "default": "1:1"},
        "resolution": {"enum": ["2k", "4k"]},
    }
    params = {"ratio": "16:9", "size": "2K", "resolution": "2K"}
    assert gateway.parameters(item, params, [], explicit=params) == {"size": "16:9", "resolution": "2k"}
    params = {"ratio": "1:1", "size": "16:9"}
    assert gateway.parameters(item, params, [], explicit=params) == {"size": "16:9"}
    item["parameters"] = {"size": {"enum": ["1K", "2K"]}, "aspect_ratio": {"enum": ["1:1", "16:9"]}}
    params = {"size": "1K", "resolution": "2k", "ratio": "16:9"}
    assert gateway.parameters(item, params, [], explicit=["resolution", "ratio"]) == {
        "size": "2K", "aspect_ratio": "16:9"}
    item["parameters"] = {"size": {"enum": ["1024x1024", "1536x1024"], "default": "1024x1024"}}
    assert gateway.parameters(item, params, [], explicit=params) == {"size": "1024x1024"}


def test_music_does_not_inherit_canvas_video_duration():
    item = model_for("audio").pricing_config["hispeed"]
    item["parameters"] = {"duration": {"type": "integer", "minimum": 10}}
    params = {"canvas_context": {"node_id": "music"}, "duration": 5}
    assert not gateway.parameters(item, params, [])
    params["duration"] = 12
    assert gateway.parameters(item, params, []) == {"duration": 12}
