"""Public task/catalog DTOs exclude merchant-only accounting and routing data."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as service
from applications.hidata_backend.hidata_common_backend.src.service.open_runtime_service import public_supplier


@pytest.mark.parametrize('status,settled',[('success',True),('failed',True),('cancelled',True),('processing',False)])
def test_public_billing_only_contains_customer_settlement_state(status,settled):
    snapshot={'commercial':{'source':'hispeed_cost_multiplier','sale':{'multiplier':'1.5'}},
        'policy':{'point_value_cny':'0.01'},
        'settlement_result':{'provider_cost_cny':'0.58477','sale_amount_cny':'0.877155','cost_source':'supplier_receipt','capped_at_quote':True}}
    original=deepcopy(snapshot)
    result=service._billing(SimpleNamespace(status=status,cost_point=88,pricing_snapshot=snapshot))
    assert result=={'settled':settled,'capped_at_quote':True}
    assert snapshot==original  # Server-side accounting data stays intact.


def test_public_model_keeps_media_classification_without_connection_or_price_details():
    connection=SimpleNamespace(label='private-merchant-name',upstream_model='private-model-route',catalog={
        'supplier_label':'private-merchant-name','category':'audio',
        'pricing':{'channel_groups':[{'user_price_rmb':'0.58477','channel_id':'private-channel'}]}})
    assert public_supplier(connection)=={'category':'audio'}
