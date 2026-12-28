"""HiSpeed cost pricing must never inherit unrelated retail rules."""
from copy import deepcopy
from decimal import Decimal, localcontext

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()

from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_pricing as prices
from applications.hidata_backend.hidata_common_backend.src.utils.open_image_context import published_sale_request, published_pricing_request
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

CONFIG = {"version":1,"enabled":True,"currency":"CNY",
    "quote_rule":{"strategy":"fixed","price":"0.20"},
    "settlement_rule":{"strategy":"fixed","price":"0.20"}}


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema(
        point_value_cny='0.01', target_margin_rate='0.6', minimum_charge_points=100, usd_cny_rate='7'))


def quote(kind='image', factor='1.5', config=CONFIG, *, code='test-cost'):
    with published_sale_request(factor), published_pricing_request(code, config):
        return PricingService.calculate_quote(config, {}, [], 'cup', model_code=code, model_type=kind,
            commercial={'module':'canvas','sale':{'mode':'multiplier','multiplier':'2.5'}})


@pytest.mark.parametrize('kind',['image','video','audio'])
def test_every_publication_uses_cost_times_default_instead_of_canvas_or_margin(policy,kind):
    result=quote(kind)
    assert result.point==30 and result.sale_amount_cny==Decimal('0.30')
    assert result.pricing_snapshot['commercial']['source']==prices.SOURCE
    settled=PricingService.calculate_settlement(result.pricing_snapshot,{'output_count':1})
    assert settled.point==30
    assert settled.pricing_snapshot['settlement_result']['cost_source']=='published_rule'


@pytest.mark.parametrize('cost,points', [('0',0),('0.00001',1),('0.01',2),
    ('0.0200000000000000000000000000001',4),('0.064368',10),('0.481946',73),('0.041710',7),('0.017950',3),('0.032760',5),('0.471118',71)])
def test_paid_receipts_override_configured_estimates_and_round_once(policy,cost,points):
    snapshot=quote().pricing_snapshot
    result=PricingService.calculate_settlement(snapshot,{'usage':{'provider_cost_cny':cost}})
    assert result.point==points and result.provider_cost_cny==Decimal(cost)
    with localcontext() as ctx:
        ctx.prec=100
        assert result.sale_amount_cny==Decimal(cost)*Decimal('1.5')
    assert result.pricing_snapshot['settlement_result']['cost_source']=='supplier_receipt'


@pytest.mark.parametrize('cost',[None,True,'NaN','Infinity','-0.01','1e999999999'])
def test_invalid_paid_receipt_cannot_fall_back_to_fixed_cost(policy,cost):
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(quote().pricing_snapshot,{'usage':{'provider_cost_cny':cost}})


def test_required_receipt_does_not_fall_back_and_old_task_keeps_its_multiplier(policy):
    snapshot=quote().pricing_snapshot
    snapshot['commercial']['require_cost_receipt']=True
    with pytest.raises(BusinessException):PricingService.calculate_settlement(snapshot, {})
    accepted=deepcopy(snapshot)
    with published_sale_request('3'):
        settled=PricingService.calculate_settlement(accepted, {'provider_cost_cny':'0.10'})
    assert settled.point==15 and settled.pricing_snapshot['commercial']['sale']['multiplier']=='1.5'
    assert quote(factor='2').point==40


def test_usd_cost_conversion_uses_locked_policy_and_receipt_is_already_cny(policy):
    config=deepcopy(CONFIG);config['currency']='USD'
    result=quote(config=config)
    assert result.point==210
    assert PricingService.calculate_settlement(result.pricing_snapshot,{}).point==210
    assert PricingService.calculate_settlement(result.pricing_snapshot,{'provider_cost_cny':'0.20'}).point==30


def test_native_provider_sale_default_cannot_replace_hispeed_price(policy,monkeypatch):
    from applications.hidata_backend.shared.providers.token6688_video import ALL_MODELS
    monkeypatch.setattr('applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing.quoted_config',lambda *args:deepcopy(CONFIG))
    assert quote(kind='video',code=next(iter(ALL_MODELS))).point==30


def test_non_hispeed_requests_keep_existing_retail_pricing(policy):
    original=PricingService.calculate_quote(CONFIG,{},[],'cup',commercial={'module':'canvas','sale':{'mode':'multiplier','multiplier':'2.5'}})
    assert original.sale_amount_cny==Decimal('0.50')


def test_absent_price_follows_default_and_explicit_override_one_is_preserved():
    assert prices.public_price({})=={'mode':'cost_multiplier','multiplier':'1.5','source':'default','default_multiplier':'1.5'}
    assert prices.public_price({'retail_multiplier':'1'})['multiplier']=='1'
