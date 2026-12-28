from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_manage_backend.src.service import billing_service as billing
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def test_real_gateway_payment_requires_original_channel_refund_before_local_mutation(monkeypatch):
    order = SimpleNamespace(id=7, user_id=9, status='paid', metadata={}, save=Mock())
    orders = Mock()
    orders.select_for_update.return_value.select_related.return_value.filter.return_value.first.return_value = order
    payments = Mock()
    payments.filter.return_value.exists.return_value = True
    monkeypatch.setattr(billing.Order, 'objects', orders)
    monkeypatch.setattr(billing.Payment, 'objects', payments)
    monkeypatch.setattr(billing.BillingMapper, 'get_point_account_for_update', lambda _: None)
    with pytest.raises(BusinessException, match='原路退款'):
        unwrap(billing.BillingManageService.refund_order)('ORDER-QA', 'QA')
    assert order.status == 'paid'
    order.save.assert_not_called()
    payments.filter.assert_called_once_with(order_id=7, channel__in=['alipay', 'wechat_pay'], status='success')
