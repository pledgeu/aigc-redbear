"""HTTP contract checks for both development and the production compatibility router."""
from dataclasses import fields
import importlib
import os
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()

controller = importlib.import_module(
    "applications.hidata_manage_backend.src.provider_balance_controller"
    if os.getenv("HIDATA_PROVIDER_BALANCE_PRODUCTION_TEST") == "1" else
    "applications.hidata_backend.hidata_manage_backend.src.controller.ai_controller"
)
PREFIX = '/api/admin/aiproviders'
SERVICE = 'applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service.ProviderBalanceService'


@pytest.fixture
def app(monkeypatch):
    if os.getenv("HIDATA_PROVIDER_BALANCE_PRODUCTION_TEST") == "1":
        from django.db.backends.base.base import BaseDatabaseWrapper
        # Production probes a connection before invoking even a mocked endpoint.
        monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", lambda self: None)
        security = importlib.import_module("applications.hidata_manage_backend.src.security")
        # The production decorator revalidates the session. Mock its database lookup;
        # dependency authentication itself is exercised by all anonymous requests below.
        monkeypatch.setattr(security, "_validated_admin", lambda identity: identity)
    app = FastAPI()
    app.include_router(controller.provider_router)
    return app


@pytest.mark.parametrize('method,path,body', [
    ('GET', '/balances', None), ('POST', '/balances/settle', None),
    ('PUT', '/a/balance', {'balance': '1000'}),
    ('POST', '/a/balance/recharge', {'amount': '1000', 'request_id': str(uuid4())}),
    ('GET', '/a/balance/details', None),
    ('PUT', '/a/balance/calls/t1', {'cost_cny': '1.23', 'note': '核对账单'}),
])
def test_all_balance_endpoints_require_login(app, method, path, body):
    with TestClient(app) as client:
        response = client.request(method, PREFIX + path, json=body)
    assert response.status_code == 401


def authenticated(app):
    values = dict(user_id=7, account='ops@example.com', username='Ops', role='super_admin')
    available = {field.name for field in fields(controller.AdminIdentity)}
    if 'session_id' in available:
        values.update(session_id='offline-session', session_version=1)
    app.dependency_overrides[controller.ADMIN_REQUIRED.dependency] = lambda: controller.AdminIdentity(**values)
    return TestClient(app)


def test_existing_browser_snapshot_and_legacy_put_remain_accepted(app):
    with authenticated(app) as client, patch(SERVICE + '.snapshot', return_value={'providers': [{'code': 'a', 'balance': '1000', 'average_30d': '1', 'alert_threshold': '3', 'days_remaining': 1000, 'warning': False}]}), patch(SERVICE + '.upsert', return_value={'code': 'a', 'balance': '1000'}) as save:
        assert client.get(PREFIX + '/balances').json()['data']['providers'][0]['balance'] == '1000'
        response = client.put(PREFIX + '/a/balance', json={'name': 'A', 'initial_balance': 1000, 'daily_cost': 10, 'alert_email': 'ops@example.com', 'enabled': True})
        assert response.status_code == 200
        assert save.call_args.kwargs['actor'] == '7:ops@example.com'


def test_new_frontend_recharge_uses_exact_decimal_and_idempotency_key(app):
    key = str(uuid4())
    with authenticated(app) as client, patch(SERVICE + '.recharge', return_value={'code': 'a', 'balance': '2000'}) as recharge:
        response = client.post(PREFIX + '/a/balance/recharge', json={'amount': '1000.000001', 'request_id': key, 'note': '银行转账'})
        assert response.status_code == 200
        assert str(recharge.call_args.args[1]) == '1000.000001'
        assert recharge.call_args.args[2:] == (key, '7:ops@example.com', '银行转账')


@pytest.mark.parametrize('path,method,body', [
    ('/a/balance/recharge', 'POST', {'amount': '0', 'request_id': str(uuid4())}),
    ('/a/balance/recharge', 'POST', {'amount': 'NaN', 'request_id': str(uuid4())}),
    ('/a/balance/recharge', 'POST', {'amount': '10', 'request_id': 'bad'}),
    ('/a/balance', 'PUT', {'balance': '-1'}),
    ('/a/balance', 'PUT', {'balance': 'Infinity'}),
    ('/a/balance/calls/t', 'PUT', {'cost_cny': '1', 'note': ''}),
    ('/a/balance/details?kind=secret', 'GET', None),
    ('/a/balance/details?limit=201', 'GET', None),
])
def test_invalid_requests_fail_before_financial_mutation(app, path, method, body):
    with authenticated(app) as client:
        assert client.request(method, PREFIX + path, json=body).status_code == 422
