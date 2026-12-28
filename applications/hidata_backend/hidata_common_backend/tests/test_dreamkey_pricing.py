from decimal import Decimal
from math import ceil

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.shared.providers import dreamkey


@pytest.fixture(autouse=True)
def pricing(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(point_value_cny=".01", target_margin_rate=".5", usd_cny_rate="7.2", minimum_charge_points=1))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: None)


@pytest.mark.parametrize("resolution", list(dreamkey.RATES))
@pytest.mark.parametrize("video_input", [False, True])
@pytest.mark.parametrize("audio_count", [0, 2])
def test_resolution_cost_quote_and_actual_tokens_settlement(resolution, video_input, audio_count, monkeypatch):
    files = [{"role": "reference_video"}] if video_input else []
    files.extend({"role": "reference_audio"} for _ in range(audio_count))
    quote = PricingService.calculate_quote(dreamkey.pricing(), {"resolution": resolution, "duration": 5}, files,
        "test", model_code=dreamkey.CODE, model_type="video")
    rate = Decimal((dreamkey.VIDEO_RATES if video_input else dreamkey.RATES)[resolution])
    estimate = Decimal(dreamkey.TOKENS_PER_SECOND[resolution]) * 5 * (2 if video_input else 1)
    assert quote.provider_cost_cny == estimate * rate / 1000000
    assert quote.sale_amount_cny == quote.provider_cost_cny * Decimal("1.6")
    assert quote.point == ceil(quote.sale_amount_cny * 100)
    assert quote.pricing_snapshot["policy"]["settlement_overage_policy"] == "charge_balance_if_available"
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: pytest.fail("Settlement must use the saved snapshot"))
    settled = PricingService.calculate_settlement(quote.pricing_snapshot, {"usage": {"total_tokens": 43210}})
    assert settled.provider_cost_cny == Decimal(43210) * rate / 1000000
    assert settled.sale_amount_cny == settled.provider_cost_cny * Decimal("1.6")


def test_existing_scalar_token_snapshot_keeps_its_contract():
    rule = {"strategy": "video_token", "with_video_input_per_million": "28", "without_video_input_per_million": "46", "usage_token_field": "usage.total_tokens"}
    config = {"currency": "CNY", "quote_rule": {"strategy": "fixed", "price": "1"}, "settlement_rule": rule}
    quote = PricingService.calculate_quote(config, {}, [], "test", commercial={"sale": {"mode": "multiplier", "multiplier": "2"}})
    settled = PricingService.calculate_settlement(quote.pricing_snapshot, {"usage": {"total_tokens": 100000}})
    assert settled.provider_cost_cny == Decimal("4.6") and settled.sale_amount_cny == Decimal("9.2")


def test_catalog_offers_frames_and_reference_modes_without_native_editing():
    assert "first_last_frame" in dreamkey.capabilities()["modes"]
    assert "reference_to_video" in dreamkey.capabilities()["modes"]
    assert "video_to_video" not in dreamkey.capabilities()["modes"]
