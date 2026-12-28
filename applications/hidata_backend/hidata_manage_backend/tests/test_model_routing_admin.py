"""Admin policy HTTP contracts, including old open browser payloads."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_manage_backend.src.controller import model_policy_controller as controller
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService


@pytest.fixture
def api(monkeypatch):
    from django.db.backends.base.base import BaseDatabaseWrapper
    monkeypatch.setattr(BaseDatabaseWrapper, 'ensure_connection', lambda self: None)
    monkeypatch.setattr(controller.transaction, 'atomic', nullcontext)
    monkeypatch.setattr(controller.transaction, 'on_commit', lambda fn: fn())
    monkeypatch.setattr(AiService, 'clear_catalog_cache', lambda: None)
    monkeypatch.setattr(controller, 'audit', lambda *args: None)
    monkeypatch.setattr(controller, 'family_routes', lambda _: {'a': ['model-a'], 'b': ['model-b']})
    monkeypatch.setattr(controller, 'read_provider_policy', lambda _: controller.ProviderPolicy(enabled_provider_codes=['a','b'], primary_provider_code='a', strategy='round_robin', cooldown_seconds=120))
    monkeypatch.setattr(controller, 'provider_policy_report', lambda family: {'family_code':family, 'routes':[{'provider_code':'a','available':True}]})
    monkeypatch.setattr(controller.AiModel, 'objects', SimpleNamespace(select_for_update=lambda: SimpleNamespace(filter=lambda **kw: SimpleNamespace(order_by=lambda _: []))))
    save = Mock()
    monkeypatch.setattr(controller.SystemConfig, 'objects', SimpleNamespace(update_or_create=save))
    app = FastAPI(); app.include_router(controller.router)
    return app, save


def test_policy_endpoints_require_admin(api):
    app, save = api
    with TestClient(app) as client:
        assert client.get('/api/admin/model-provider-routes').status_code == 401
        assert client.put('/api/admin/model-provider-routes/image2', json={'enabled_provider_codes':['a'], 'primary_provider_code':'a'}).status_code == 401
    save.assert_not_called()


@pytest.mark.parametrize('new_fields', [{}, {'strategy':'priority','cooldown_seconds':0}])
def test_old_browser_keeps_new_settings_and_new_browser_can_update(api, new_fields):
    app, save = api
    app.dependency_overrides[controller.ADMIN_REQUIRED.dependency] = lambda: SimpleNamespace(user_id=7)
    with TestClient(app) as client:
        response = client.put('/api/admin/model-provider-routes/image2', json={'enabled_provider_codes':['a'], 'primary_provider_code':'a', **new_fields})
    assert response.status_code == 200, response.text
    saved = save.call_args.kwargs['defaults']['config_value']
    assert saved['strategy'] == new_fields.get('strategy', 'round_robin')
    assert saved['cooldown_seconds'] == new_fields.get('cooldown_seconds', 120)


def test_unknown_strategy_is_rejected_before_write(api):
    app, save = api
    app.dependency_overrides[controller.ADMIN_REQUIRED.dependency] = lambda: SimpleNamespace(user_id=7)
    with TestClient(app) as client:
        assert client.put('/api/admin/model-provider-routes/image2', json={'enabled_provider_codes':['a'], 'primary_provider_code':'a','strategy':'random'}).status_code == 422
    save.assert_not_called()
