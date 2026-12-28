from decimal import Decimal
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import pricing, retail_sale
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService

@pytest.fixture(autouse=True)
def policy(monkeypatch):
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: tariffs.ModuleTariff(revision=2, sale=retail_sale('jinchuan-minimax-h3')))

def quote(duration=5):
    params = {'duration': duration, 'resolution': '768p'}
    return PricingService.calculate_quote(pricing_config=pricing('jinchuan-minimax-h3'), params=params,
        input_files=[], prompt='Tea', model_code='jinchuan-minimax-h3', model_type='video')

@pytest.mark.parametrize('duration', range(4, 16))
def test_exact_requested_second_price_and_provider_cost(duration):
    result = quote(duration)
    assert result.point == duration * 17
    assert result.provider_cost_cny == Decimal('0.104') * duration
    settled = PricingService.calculate_settlement(result.pricing_snapshot,
        {'usage': {'requested_video_duration': duration, 'output_video_duration': duration - .2}})
    assert settled.point == duration * 17

def test_old_quotes_keep_16x_and_new_quotes_keep_017_after_reprice(monkeypatch):
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: tariffs.ModuleTariff(revision=1, sale={'mode':'multiplier','multiplier':'1.6'}))
    old = quote()
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: tariffs.ModuleTariff(revision=2, sale=retail_sale('jinchuan-minimax-h3')))
    new = quote()
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: tariffs.ModuleTariff(revision=3, sale={'mode':'fixed','billing_unit':'second','unit_price_cny':'.2'}))
    usage={'usage':{'requested_video_duration':5,'output_video_duration':5}}
    assert PricingService.calculate_settlement(old.pricing_snapshot,usage).point == 84
    assert PricingService.calculate_settlement(new.pricing_snapshot,usage).point == 85
    assert quote().point == 100

def test_old_fixed_video_rule_still_means_per_video(monkeypatch):
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: tariffs.ModuleTariff(sale={'mode':'fixed','unit_price_cny':'.17'}))
    result = quote(15)
    assert result.point == 17
    assert "billing_unit" not in result.pricing_snapshot["commercial"]["sale"]

@pytest.mark.parametrize('seconds', [0, -1, 'NaN', 'Infinity'])
def test_second_rule_rejects_invalid_requested_duration(seconds):
    with pytest.raises(ValueError):
        tariffs.apply_sale_rule(Decimal('.104'), {'media_type':'video','sale':retail_sale('jinchuan-minimax-h3')}, {'params':{'duration':seconds}})


def test_old_catalog_estimator_gets_equivalent_multiplier_without_changing_billing():
    config, commercial = tariffs.commercial_context(module='canvas', model_code='jinchuan-minimax-h3', media_type='video', pricing_config=pricing('jinchuan-minimax-h3'))
    public_sale = tariffs.catalog_sale_rule(config, commercial)
    assert public_sale['mode'] == 'multiplier'
    for seconds in range(4, 16):
        estimate = Decimal('.104') * seconds * Decimal(public_sale['multiplier'])
        assert estimate.quantize(Decimal('.00000001')) == Decimal('.17') * seconds
    assert commercial['sale']['billing_unit'] == 'second'
    assert quote().point == 85


def test_catalog_does_not_convert_non_linear_or_other_model_tariffs():
    config = pricing('jinchuan-minimax-h3')
    commercial = {'model_code':'other-video','sale':retail_sale('jinchuan-minimax-h3')}
    assert tariffs.catalog_sale_rule(config, commercial) == commercial['sale']
    commercial['model_code'] = 'jinchuan-minimax-h3'
    config['quote_rule']['request_parameter_surcharges'] = {'search': {'true': '.1'}}
    assert tariffs.catalog_sale_rule(config, commercial) == commercial['sale']
