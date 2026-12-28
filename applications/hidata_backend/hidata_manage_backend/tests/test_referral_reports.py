"""Small offline regression for company attribution and financial report scope."""
from decimal import Decimal

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.utils import timezone
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import Order, Plan, UserPointAccount
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import COMPANY_PREFIX, bind_registration
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_manage_backend.src.service.referral_report_service import list_company_users, list_company_user_orders

_ensure_connection = BaseDatabaseWrapper.ensure_connection


@pytest.fixture(autouse=True)
def isolated_database(monkeypatch):
    config = dict(connections['default'].settings_dict)
    config.update(ENGINE='django.db.backends.sqlite3', NAME=':memory:', OPTIONS={}, TIME_ZONE=None)
    database = DatabaseWrapper(config, alias='default')
    monkeypatch.setattr(database, 'ensure_connection', lambda: _ensure_connection(database))
    monkeypatch.setattr(connections._connections, 'default', database)
    models = (User, UserProfile, UserPointAccount, Plan, Order, SystemConfig)
    for model in models:
        monkeypatch.setattr(model._meta, 'db_table', model._meta.db_table.split('.')[-1].strip('"'))
    with database.schema_editor() as editor:
        for model in models:
            editor.create_model(model)
    SystemConfig.objects.create(config_key=COMPANY_PREFIX + 'ACME', config_value={
        'code': 'ACME', 'company_name': '示例公司', 'recipient_user_id': 99,
    }, status=1)
    yield
    database.close()


def user(account, code='ACME'):
    value = User.objects.create(account=account, password_hash='!')
    profile = UserProfile.objects.create(user=value)
    if code:
        bind_registration(profile, code)
    return value


def order(owner, number, amount, kind='point_recharge', status='paid', currency='CNY'):
    return Order.objects.create(user=owner, order_no=number, amount=Decimal(amount),
                                order_type=kind, status=status, currency=currency,
                                paid_at=timezone.now() if status in ('paid', 'refunded') else None)


def test_company_users_counts_balance_and_paid_amounts_without_join_duplicates():
    paying = user('paying', 'acme')  # Codes are case insensitive and stored canonically.
    empty = user('empty')
    outsider = user('outsider', None)
    UserPointAccount.objects.create(user=paying, balance=123, frozen_balance=7)
    order(paying, 'one', '12.30')
    order(paying, 'two', '5.20')
    order(paying, 'plan', '29', kind='plan_purchase')
    order(paying, 'pending', '100', status='pending')
    order(paying, 'refund', '200', status='refunded')
    order(paying, 'usd', '300', currency='USD')
    order(outsider, 'outside', '999')
    result = list_company_users('ACME')
    assert result['total'] == 2
    rows = {row['id']: row for row in result['items']}
    assert rows[paying.id]['points_balance'] == 123
    assert rows[paying.id]['frozen_points'] == 7
    assert rows[paying.id]['recharge_amount'] == '17.50'
    assert rows[paying.id]['plan_amount'] == '29.00'
    assert rows[paying.id]['paid_order_count'] == 3
    assert rows[empty.id]['recharge_amount'] == '0.00'
    assert rows[empty.id]['points_balance'] == 0
    assert list_company_users('ACME', offset=1, limit=1)['total'] == 2
    assert len(list_company_users('ACME', offset=1, limit=1)['items']) == 1


def test_disabled_company_keeps_reports_and_orders_cannot_cross_company_scope():
    member = user('member')
    outsider = user('outsider', None)
    order(member, 'paid', '10')
    order(member, 'refund', '20', status='refunded')
    SystemConfig.objects.filter(config_key=COMPANY_PREFIX + 'ACME').update(status=2)
    assert list_company_users('ACME')['total'] == 1
    history = list_company_user_orders('ACME', member.id, limit=1)
    assert history['total'] == 2
    assert history['items'][0]['status'] == 'refunded'
    for code, user_id in [('ACME', outsider.id), ('MISSING', member.id)]:
        with pytest.raises(BusinessException) as error:
            list_company_user_orders(code, user_id)
        assert error.value.status_code == 404
    with pytest.raises(BusinessException):
        user('new_member')
