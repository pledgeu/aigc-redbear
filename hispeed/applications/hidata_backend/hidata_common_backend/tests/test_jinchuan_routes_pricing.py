from decimal import Decimal, ROUND_CEILING
from types import SimpleNamespace

import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import MODELS, pricing, capabilities
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service as routes
from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper


@pytest.fixture(autouse=True)
def policy(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))


CASES = [(code, resolution, video) for code, spec in MODELS.items()
         for resolution in spec["prices"] for video in (False, True) if not video or spec.get("videos")]


@pytest.mark.parametrize("code,resolution,video", CASES)
def test_cost_plus_surcharge_times_16_and_settlement_snapshot(code, resolution, video):
    spec = MODELS[code]
    inputs = [{"role": "reference_image"}] * 3
    if video:
        inputs += [{"role": "reference_video", "duration": 3}, {"role": "reference_video", "duration": 2}]
    quote = PricingService.calculate_quote(pricing_config=pricing(code),
        params={"resolution": resolution, "duration": 5}, input_files=inputs, prompt="Tea",
        commercial={"sale": {"mode": "multiplier", "multiplier": "1.6"}})
    rate = Decimal(spec["prices"][resolution])
    if video:
        rate += Decimal(spec.get("video_surcharges", {}).get(resolution, "0"))
    expected = int((rate * 5 * Decimal("1.6") / Decimal("0.01")).to_integral_value(rounding=ROUND_CEILING))
    assert quote.point == expected
    assert Decimal(quote.pricing_snapshot["quote_result"]["provider_cost_cny"]) == rate * 5
    # Provider bills requested seconds; neither shorter output nor actual input seconds changes the tariff.
    settled = PricingService.calculate_settlement(quote.pricing_snapshot,
        {"image_count": 3, "usage": {"requested_video_duration": 5, "output_video_duration": 4.8, "input_video_duration": 5}})
    assert settled.point == expected


@pytest.mark.parametrize("code", [code for code in MODELS if code != "jinchuan-seedance-2-5"])
def test_switching_old_model_selects_new_channel_and_back(monkeypatch, code):
    spec = MODELS[code]
    old_provider = next(p for p, codes in routes.family_routes(spec["family"]).items() if spec["source"] in codes)
    old = SimpleNamespace(code=spec["source"], provider=SimpleNamespace(code=old_provider))
    new = SimpleNamespace(code=code, provider=SimpleNamespace(code="jinchuan"))
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", {old.code: old, new.code: new}.get)
    monkeypatch.setattr(routes, "read_access", lambda _: routes.ModelAccess())
    for preferred, expected in [("jinchuan", new), (old_provider, old)]:
        monkeypatch.setattr(routes, "read_provider_policy", lambda family="seedance2.0": routes.ProviderPolicy(
            enabled_provider_codes=[old_provider, "jinchuan"], primary_provider_code=preferred))
        assert routes.select_generation_model(1, old.code) is expected
        assert routes.select_generation_model(1, new.code) is expected


def test_catalog_and_adapter_agree():
    from applications.hidata_aiend.src.provider.jinchuan.models import MODELS as adapter_models
    from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
    for code in MODELS:
        catalog, adapter = get_model_capabilities(code), adapter_models[code]
        assert catalog == capabilities(code)
        assert set(catalog["resolutions"]) == set(adapter["resolutions"])
        assert set(catalog["durations"]) == set(adapter["durations"])
        for kind in ("images", "videos", "audios"):
            assert catalog["max_reference_" + kind] == adapter[kind]
        assert ("text_to_video" in catalog["modes"]) == adapter["text"]
        assert ("first_last_frame" in catalog["modes"]) == adapter["frames"]
