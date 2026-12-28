from decimal import Decimal
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service.vega_catalog import fixed_video_price

@pytest.mark.parametrize('point_value', ['0.01', '0.02'])
@pytest.mark.parametrize('duration,resolution', [(4,'480p'),(15,'1080p'),(30,'4k')])
def test_vega_quote_and_settlement_are_100_points(monkeypatch, point_value, duration, resolution):
    policy=GlobalPricingPolicySchema(point_value_cny=point_value,target_margin_rate='0.5',usd_cny_rate='7.2')
    monkeypatch.setattr(PricingService,'_load_global_policy',staticmethod(lambda:policy))
    config,tariff=fixed_video_price(policy)
    quote=PricingService.calculate_quote(pricing_config=config,commercial={'media_type':'video','sale':tariff.sale.model_dump(mode='json')},params={'duration':duration,'resolution':resolution},input_files=[],prompt='A cup')
    assert quote.point==100
    settled=PricingService.calculate_settlement(quote.pricing_snapshot,{'output_video_duration':duration})
    assert settled.point==100
    assert quote.sale_amount_cny==Decimal(100)*policy.point_value_cny
