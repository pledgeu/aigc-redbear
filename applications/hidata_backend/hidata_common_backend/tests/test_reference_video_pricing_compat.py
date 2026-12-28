from copy import deepcopy
from decimal import Decimal

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny="0.01", target_margin_rate="0", usd_cny_rate="7", minimum_charge_points=1))
    rule = {"strategy": "video_duration", "default_resolution": "720p",
            "price_per_second": {"720p": "0.8320"},
            "reference_video_price_per_second": {"720p": "0.7569"},
            "reference_video_billing": "max_reference_ceil_or_two_thirds_output",
            "usage_output_duration_field": "usage.requested_video_duration"}
    return {"currency": "CNY", "quote_rule": rule, "settlement_rule": deepcopy(rule)}


def quote(config, durations):
    return PricingService.calculate_quote(pricing_config=config,
        params={"resolution": "720p", "duration": 15},
        input_files=[{"role": "reference_image"}] + [
            {"role": "reference_video", "duration": duration} for duration in durations],
        prompt="商品广告", commercial={"sale": {"mode": "multiplier", "multiplier": "2.5"}})


@pytest.mark.parametrize("durations,billed", [([], 0), ([3], 10), ([5.1, 5.1], 12), ([12, 3], 15)])
def test_quote_and_settlement_share_reference_rule(config, durations, billed):
    result = quote(config, durations)
    assert result.provider_cost == Decimal("0.8320") * 15 + Decimal("0.7569") * billed
    settled = PricingService.calculate_settlement(result.pricing_snapshot,
        {"usage": {"requested_video_duration": 15, "output_video_duration": 14.8}})
    assert settled.provider_cost == result.provider_cost
    assert settled.point == result.point


def test_legacy_snapshot_without_reference_fields_keeps_original_cost(config):
    for phase in ("quote_rule", "settlement_rule"):
        config[phase].pop("reference_video_price_per_second")
        config[phase].pop("reference_video_billing")
    result = quote(config, [5])
    snapshot = deepcopy(result.pricing_snapshot)
    for phase in ("quote_rule", "settlement_rule"):
        snapshot["model_pricing"][phase].pop("reference_video_price_per_second")
        snapshot["model_pricing"][phase].pop("reference_video_billing")
    snapshot["quote_context"].pop("reference_video_durations")
    settled = PricingService.calculate_settlement(snapshot, {"usage": {"requested_video_duration": 15}})
    assert result.provider_cost == settled.provider_cost == Decimal("12.4800")
    assert result.point == settled.point


@pytest.mark.parametrize("duration", [None, 0, -1])
def test_missing_reference_duration_does_not_underquote(config, duration):
    with pytest.raises(BusinessException, match="有效时长|不能小于0"):
        quote(config, [duration])
