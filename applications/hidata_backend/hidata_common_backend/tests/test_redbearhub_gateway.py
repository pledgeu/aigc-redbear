"""Test against the production provider using only in-memory transports."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from applications.hidata_aiend.src.provider.redbearhub import catalog
from applications.hidata_aiend.src.utils.exception import BusinessException as AIEndError
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import (
    hispeed_gateway as gateway, model_access_service as access, module_pricing_service as sales,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import _mapped_models
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.shared.providers import hispeed as provider


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(provider, "PROVIDER_CODE", "redbearhub")
    monkeypatch.setattr(provider, "PREFIX", "redbearhub-")
    monkeypatch.setattr(provider, "REDBEARHUB", True)
    monkeypatch.setattr(provider, "REQUEST_KEY", "redbearhub_request")
    monkeypatch.setenv("REDBEARHUB_API_KEY", "offline-only")
    monkeypatch.setenv("REDBEARHUB_MODEL_POINTS_JSON", '{"qwen3.6-flash":17,"happywan":43}')
    monkeypatch.setattr(sales, "read_tariff", lambda *_: None)
    policy = GlobalPricingPolicySchema(point_value_cny="0.01", target_margin_rate="0.5", usd_cny_rate="7")
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: policy)
    monkeypatch.setattr(gateway, "_call", lambda action, body: catalog.prepare_quote(body))
    return _mapped_models(catalog.catalog())


@pytest.mark.parametrize("model_id, family, price", [("qwen3.6-flash", "text", 17), ("happywan", "video", 43)])
def test_hub_pricing_and_dispatch(hub, model_id, family, price, monkeypatch):
    code = "redbearhub-" + model_id
    model = SimpleNamespace(**hub[code], code=code, provider=SimpleNamespace(code="redbearhub"))
    monkeypatch.setattr(access, "select_generation_model", lambda *_: model)
    assert not provider.is_allowed("hispeed", "hispeed-" + model_id)
    data = GenerateTaskCreateSchema(model_code=code, prompt="test", task_type="text_to_" + family)
    _, _, _, quote = GenerateService._prepare_generation_request(1, data)
    assert quote.point == price
    frozen = quote.pricing_snapshot["redbearhub_request"]
    assert frozen["model"] == model_id and frozen["max_points"] == price
    assert "hispeed_request" not in quote.pricing_snapshot
    task = SimpleNamespace(task_id="GTlocal", model=model, pricing_snapshot=quote.pricing_snapshot)
    result = {"model": model_id, "provider_name": "redbearhub", "provider_task_id": "test-result",
              "usage": {"charged_points": price}}
    post = Mock(return_value={"state": "completed", "provider_task_id": "test-result", "result": result})
    monkeypatch.setattr(gateway.aiend_client, "provider_job", post)
    save = Mock()
    assert gateway.advance(task, {"model_code": code, "provider_code": "redbearhub"}, {}, save) == result
    assert post.call_args.args[0]["model"] == "redbearhub/" + model_id
    if family == "text":
        assert [c.args[0]["phase"] for c in save.call_args_list] == ["submitting", "completed"]
    assert PricingService.calculate_settlement(quote.pricing_snapshot, result).point == price


def test_canvas_whole_seconds_are_quoted_as_integers_without_rounding(hub):
    # CanvasNodeSchema serializes an integer duration as a float.
    metadata = hub["redbearhub-happywan"]["pricing_config"]["redbearhub"]
    params = {"duration": 4.0, "resolution": "480P", "ratio": "16:9", "generate_audio": False}
    receipt = gateway.quote(metadata, params, [], "海边")
    assert type(receipt["parameters"]["duration"]) is int
    assert receipt["parameters"]["duration"] == 4
    assert catalog.validate_submission(receipt)[1]["parameters"]["duration"] == 4
    with pytest.raises(AIEndError, match="duration"):
        gateway.quote(metadata, {**params, "duration": 4.5}, [], "海边")


@pytest.mark.parametrize("value", ["", "wrong", "0", "99", "17,99"])
def test_test_account_gate_prevents_quotes_creation_and_dispatch(hub, monkeypatch, value):
    monkeypatch.setenv("APP_GENERATION_TEST_USER_ID", value)
    data = GenerateTaskCreateSchema(model_code="redbearhub-qwen3.6-flash", prompt="test", task_type="text_to_text")
    task = SimpleNamespace(user_id=17, model=SimpleNamespace(code=data.model_code),
                           pricing_snapshot={"redbearhub_request": {"model": "qwen3.6-flash"}})
    for action in (lambda: GenerateService._prepare_generation_request(17, data),
                   lambda: GenerateService._create_task(17, data, "k", "t"),
                   lambda: gateway.advance(task, {"model_code": data.model_code}, {}, Mock())):
        with pytest.raises(gateway.BusinessException) as caught:
            action()
        assert caught.value.status_code == 403
    monkeypatch.setenv("APP_GENERATION_TEST_USER_ID", "17")
    gateway.check_generation_access(17)
