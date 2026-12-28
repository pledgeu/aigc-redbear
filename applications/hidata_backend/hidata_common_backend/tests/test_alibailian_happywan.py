"""Switching HappyWan suppliers preserves retail and meters actual input/output."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.shared.providers import happywan, token6688_video as video
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service as routes
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload as build_aiend_payload
from applications.hidata_backend.hidata_common_backend.src.service.model_route_compatibility import route_preserves_request

URL = "https://example.com/reference.mp4"
LANE = "happywan@ZQI:noface"


@pytest.fixture
def prices(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: None)
    def estimate(provider, method, path, **kw):
        assert provider == video.STABLE_PROVIDER and path == "/v1/pricing-estimate"
        params = kw["json"]["params"]
        cost = {"480p": "1.365525", "720p": "2.73105", "1080p": "5.4621"}[params["resolution"]]
        cost = Decimal(cost) * Decimal(params["duration"]) / 5 * (2 if params["videos"] else 1)
        return {"channels": [{"lane": LANE, "effective_total_rmb": str(cost)}]}
    monkeypatch.setattr(video, "call_for_provider", estimate)


@pytest.mark.parametrize("code", list(happywan.MODELS))
@pytest.mark.parametrize("resolution,index", [("480p", 0), ("720p", 1), ("1080p", 2)])
@pytest.mark.parametrize("input_seconds", [0, 3, 12.5, 45])
def test_official_discount_and_independent_reference_rate(prices, monkeypatch, code, resolution, index, input_seconds):
    monkeypatch.setattr(video, "call_for_provider", lambda *a, **k: pytest.fail("Official route must not call another supplier"))
    params = {"resolution": resolution, "duration": 6, "ratio": "21:9"}
    files = [{"role": "reference_video", "public_url": URL, "duration": input_seconds}] if input_seconds else []
    quote = PricingService.calculate_quote({}, params, files, "Test", model_code=code, model_type="video")
    spec = happywan.MODELS[code]
    input_rate = Decimal(spec["input"][index]);output_rate = Decimal(spec["output"][index])
    cost = (input_rate * Decimal(str(input_seconds)) + output_rate * 6) * Decimal("0.8")
    assert quote.provider_cost_cny == cost
    assert quote.sale_amount_cny == cost
    frozen = deepcopy(quote.pricing_snapshot)
    settled = PricingService.calculate_settlement(quote.pricing_snapshot, {"provider_name": "alibailian", "usage": {
        "input_video_duration": input_seconds, "output_video_duration": 5.5}})
    actual = (input_rate * Decimal(str(input_seconds)) + output_rate * Decimal("5.5")) * Decimal("0.8")
    assert settled.provider_cost_cny == actual and settled.sale_amount_cny == actual
    assert quote.pricing_snapshot == frozen


def test_reference_audio_does_not_add_billed_seconds(prices):
    files = [{"role": "reference_image", "public_url": URL},
             {"role": "reference_audio", "public_url": URL, "duration": 45}]
    result = PricingService.calculate_quote({}, {"duration": 5}, files, "Test", model_code=happywan.MODEL_CODE, model_type="video")
    assert result.provider_cost_cny == Decimal("1.2") and result.sale_amount_cny == Decimal("1.2")


def test_missing_usage_is_not_reported_as_actual_cost(prices):
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    result = PricingService.calculate_quote({}, {"duration": 5}, [], "Test", model_code=happywan.MODEL_CODE, model_type="video")
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(result.pricing_snapshot, {"provider_name": "alibailian", "usage": {}})
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(result.pricing_snapshot, {"provider_name": video.STABLE_PROVIDER, "usage": {"provider_cost_cny": "2"}})


def test_previous_undiscounted_fixed_sale_snapshot_keeps_its_contract(prices):
    result = PricingService.calculate_quote({}, {"duration": 5}, [], "Test", model_code=happywan.MODEL_CODE, model_type="video")
    snapshot = deepcopy(result.pricing_snapshot)
    for phase in ("quote_rule", "settlement_rule"):
        snapshot["model_pricing"][phase]["price_per_second"] = {"480p": "0.3"}
        snapshot["model_pricing"][phase].pop("input_price_per_second", None)
    snapshot["commercial"]["sale"] = {"mode": "fixed", "unit_price_cny": "2.18484"}
    snapshot["commercial"]["retail_basis"] = {"model_code": happywan.SOURCE_CODE}
    result = PricingService.calculate_settlement(snapshot, {"provider_name": "alibailian", "usage": {"input_video_duration": 0, "output_video_duration": 5}})
    assert result.sale_amount_cny == Decimal("2.18484") and result.provider_cost_cny == Decimal("1.5")


def test_old_video_snapshots_omit_the_new_optional_input_rate():
    from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import ModelPricingConfigSchema, model_pricing_snapshot
    config = happywan.pricing()
    for phase in ("quote_rule", "settlement_rule"):
        config[phase].pop("input_price_per_second")
    snapshot = model_pricing_snapshot(ModelPricingConfigSchema.model_validate(config))
    assert all("input_price_per_second" not in snapshot[phase] for phase in ("quote_rule", "settlement_rule"))


def task(code, snapshot=None):
    return NS(model=NS(code=code, provider=NS(code="alibailian" if code == happywan.MODEL_CODE else video.STABLE_PROVIDER)),
              task_type="video_to_video", prompt="Follow 视频1 without changing the subject.", negative_prompt=None,
              params={"duration": 6, "resolution": "720p", "ratio": "16:9", "generation_mode": "omni_reference"},
              input_files=[{"role": "reference_video", "public_url": URL, "duration": 3}], pricing_snapshot=snapshot or {})


def test_old_code_selects_new_provider_and_keeps_payload_and_snapshot(prices, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    source, target = task(happywan.SOURCE_CODE).model, task(happywan.MODEL_CODE).model
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: {source.code: source, target.code: target}.get(code))
    monkeypatch.setattr(routes, "read_access", lambda code: routes.ModelAccess())
    monkeypatch.setattr(routes, "read_provider_policy", lambda family: routes.ProviderPolicy(
        enabled_provider_codes=[video.STABLE_PROVIDER, "alibailian"], primary_provider_code="alibailian", cooldown_seconds=0))
    assert routes.select_generation_model(1, happywan.SOURCE_CODE) is target
    assert routes.model_family(source.code) == routes.model_family(target.code) == ("happywan", 0)
    quote = PricingService.calculate_quote(video.pricing(source.code), {"duration": 6, "resolution": "720p"}, task(source.code).input_files,
                                          "Test", model_code=source.code, model_type="video")
    original = task(source.code, quote.pricing_snapshot)
    assert route_preserves_request(original, target, build_aiend_payload)
    assert build_aiend_payload(task(target.code))["provider_options"]["videos_durations"] == [3]
    assert not route_preserves_request(task(source.code), target, build_aiend_payload)  # historical snapshots have no fallback cost contract
