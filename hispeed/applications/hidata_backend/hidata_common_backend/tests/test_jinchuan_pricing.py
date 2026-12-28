import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import (
    GENERATION_PRICING_POLICY, RUNTIME_MODEL_PRICING_CONFIGS,
)
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import provider_family


@pytest.mark.parametrize("resolution,base,extra", [("480p", "0.80", "0.4797"), ("720p", "1.20", "0.7569"), ("1080p", "1.90", "1.599")])
@pytest.mark.parametrize("durations,seconds", [([],0), ([3],4), ([2.1,2.1],6), ([5,2],7)])
def test_sd25_provider_cost_and_settlement_snapshot(monkeypatch,resolution,base,extra,durations,seconds):
    from decimal import Decimal
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    quote = PricingService.calculate_quote(
        pricing_config=RUNTIME_MODEL_PRICING_CONFIGS["jinchuan-seedance-2-5"],
        params={"resolution":resolution,"duration":5},
        input_files=[{"role":"reference_video","duration":d} for d in durations], prompt="Tea",
        commercial={"sale":{"mode":"multiplier","multiplier":"2.5"}})
    expected=Decimal(base)*5+Decimal(extra)*seconds
    assert Decimal(quote.pricing_snapshot["quote_result"]["provider_cost_cny"]) == expected
    settled=PricingService.calculate_settlement(quote.pricing_snapshot,{"usage":{"requested_video_duration":5,"output_video_duration":4.8}})
    assert settled.point==quote.point


def test_historical_pricing_snapshot_keeps_original_rate(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import _jinchuan_seedance_25_video_price
    quote=PricingService.calculate_quote(pricing_config=_jinchuan_seedance_25_video_price(),params={"resolution":"720p","duration":5},input_files=[],prompt="Tea",commercial={"sale":{"mode":"multiplier","multiplier":"2.5"}})
    settled=PricingService.calculate_settlement(quote.pricing_snapshot,{"usage":{"requested_video_duration":5}})
    assert settled.point==quote.point


def test_new_quotes_override_stale_database_cost_but_keep_module_markup():
    from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import resolve_runtime_model_pricing_config
    for code in ['jinchuan-seedance-2-5','jinchuan-kling-4']:
        stale={'quote_rule':{'strategy':'fixed','price':'0.01'}}
        resolved=resolve_runtime_model_pricing_config(code,stale)
        assert resolved==RUNTIME_MODEL_PRICING_CONFIGS[code]
        assert stale['quote_rule']['price']=='0.01'


def test_sd25_missing_reference_duration_rejects_quote(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    with pytest.raises(BusinessException,match='缺少有效时长'):
        PricingService.calculate_quote(pricing_config=RUNTIME_MODEL_PRICING_CONFIGS['jinchuan-seedance-2-5'],
            params={'resolution':'480p','duration':5},input_files=[{'role':'reference_video'}],prompt='Tea',
            commercial={'sale':{'mode':'multiplier','multiplier':'2.5'}})
