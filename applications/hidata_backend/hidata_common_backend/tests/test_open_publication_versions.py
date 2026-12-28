"""Stable public names preserve accepted tasks through revision activation and rollback."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import REAL_QUOTE
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublicationVersion
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as admin


@pytest.fixture
def versions_api(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(admin, 'audit', lambda *_: None)
    monkeypatch.setattr(admin.connections, 'probe_connection', lambda _: {'ok': True})
    app = FastAPI()
    app.include_router(admin.router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    with TestClient(app) as client:
        yield env, client, app


def authorized(app, env):
    app.dependency_overrides[admin.ADMIN_REQUIRED.dependency] = lambda: SimpleNamespace(user_id=env.user.id)


@pytest.mark.parametrize('method,path,body', [
    ('GET', '/models/image-v1/versions', None),
    ('POST', '/models/image-v1/versions', {'display_name': 'new', 'expected_version': 1}),
    ('POST', '/models/image-v1/versions/1/activate', {'expected_version': 1}),
])
def test_revision_routes_require_admin(versions_api, method, path, body):
    env, client, _ = versions_api
    if method == 'POST' and path.endswith('/versions'):
        body = revision_body(env)
    assert client.request(method, '/api/admin/open-platform'+path, json=body).status_code == 401


def revision_body(env, *, version=1, activate=True):
    return {'display_name': 'Image revision', 'connection_id': str(env.connection.pk),
            'provider_cost_cny': '0.09', 'expected_version': version, 'activate': activate,
            'parameters': {'size': {'type': 'string', 'enum': ['1024x1024']}},
            'defaults': {'size': '1024x1024'}}


def test_append_activate_rollback_pins_existing_tasks_and_idempotent_replay(versions_api):
    env, client, app = versions_api
    authorized(app, env)
    base = '/api/admin/open-platform/models/image-v1'
    _, key = make_app(env, 'customer')
    request = {'model': 'image-v1', 'prompt': 'original'}
    headers = {**auth(key), 'Idempotency-Key': 'accepted-under-version-one'}
    accepted = env.external.post('/api/open/v1/generations', json=request, headers=headers)
    assert accepted.status_code == 202, accepted.text
    old_task = GenerateTask.objects.get(task_id=accepted.json()['task_id'])
    old_snapshot = old_task.result_summary.copy()
    old_model_id = old_task.model_id
    listing = client.get(base+'/versions')
    assert listing.status_code == 200 and listing.json()['data']['active_version'] == 1
    assert [item['version'] for item in listing.json()['data']['items']] == [1]
    created = client.post(base+'/versions', json=revision_body(env))
    assert created.status_code == 201, created.text
    assert created.json()['data']['active_version'] == 2
    env.publication.refresh_from_db()
    assert env.publication.active_version == 2 and env.publication.model_id != old_model_id
    assert env.publication.model.pricing_config['quote_rule']['price'] == '0.09'
    old_task.refresh_from_db()
    assert old_task.model_id == old_model_id and old_task.result_summary == old_snapshot
    replayed = env.external.post('/api/open/v1/generations', json=request, headers=headers)
    assert replayed.json()['task_id'] == old_task.task_id
    conflict = client.post(base+'/versions', json=revision_body(env))
    assert conflict.status_code == 409
    rollback = client.post(base+'/versions/1/activate', json={'expected_version': 2})
    assert rollback.status_code == 200, rollback.text
    env.publication.refresh_from_db()
    assert env.publication.model_id == old_model_id and env.publication.active_version == 1
    assert OpenModelPublicationVersion.objects.filter(publication=env.publication).count() == 2
    # Publishing after rollback advances the history, rather than overwriting v2.
    third = client.post(base+'/versions', json=revision_body(env, activate=False))
    assert third.status_code == 201 and third.json()['data']['version']['version'] == 3
    assert third.json()['data']['active_version'] == 1
    first = OpenModelPublicationVersion.objects.get(publication=env.publication, version=1)
    first.snapshot['description'] = 'tamper'
    with pytest.raises(ValueError, match='immutable'):
        first.save()
    with pytest.raises(ValueError, match='immutable'):
        first.delete()


def test_rollback_rejects_disabled_source_and_does_not_change_active_version(versions_api):
    env, client, app = versions_api
    authorized(app, env)
    base = '/api/admin/open-platform/models/image-v1'
    created = client.post(base+'/versions', json=revision_body(env))
    assert created.status_code == 201, created.text
    env.connection.enabled = False
    env.connection.save(update_fields=['enabled'])
    response = client.post(base+'/versions/1/activate', json={'expected_version': 2})
    assert response.status_code == 409
    env.publication.refresh_from_db()
    assert env.publication.active_version == 2
    assert client.post(base+'/versions/99/activate', json={'expected_version': 2}).status_code == 404


def test_version_quotes_use_frozen_tariffs_after_activation_and_rollback(versions_api, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
    from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
    env, client, app = versions_api
    authorized(app, env)
    env.model.pricing_config = {'version': 1, 'enabled': True, 'currency': 'CNY',
        'quote_rule': {'strategy': 'fixed', 'price': '0.03'}, 'settlement_rule': {'strategy': 'fixed', 'price': '0.03'}}
    env.model.save(update_fields=['pricing_config'])
    monkeypatch.setattr(PricingService, 'calculate_quote', staticmethod(REAL_QUOTE))
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema(
        point_value_cny='0.01', target_margin_rate='0', usd_cny_rate='7'))
    monkeypatch.setattr('applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service.commercial_context',
                        lambda **kwargs: (kwargs['pricing_config'], {}))
    base = '/api/admin/open-platform/models/image-v1'
    assert client.get(base+'/versions').status_code == 200
    _, key = make_app(env, 'quoted-customer')
    body = {'model': 'image-v1', 'prompt': 'ceramic cup'}
    def quoted():
        response = env.external.post('/api/open/v1/quotes', json=body, headers=auth(key))
        assert response.status_code == 200, response.text
        return response.json()['quoted_points']
    assert quoted() == 5
    env.model.pricing_config['quote_rule']['price'] = '0.40'
    env.model.save(update_fields=['pricing_config'])
    assert quoted() == 5
    assert client.post(base+'/versions', json=revision_body(env)).status_code == 201
    assert quoted() == 14
    assert client.post(base+'/versions/1/activate', json={'expected_version': 2}).status_code == 200
    assert quoted() == 5


def test_price_override_survives_cost_version_changes_and_can_reset_or_rollback(versions_api):
    env, client, app = versions_api
    authorized(app, env)
    base='/api/admin/open-platform/models/image-v1'
    price=client.put(base+'/retail-price',json={'expected_version':1,'multiplier':'2'})
    assert price.status_code==200,price.text
    body=revision_body(env,version=2)
    revised=client.post(base+'/versions',json=body)
    assert revised.status_code==201,revised.text
    assert revised.json()['data']['version']['retail_multiplier']=='2'
    reset=client.put(base+'/retail-price',json={'expected_version':3,'multiplier':None})
    assert reset.status_code==200 and reset.json()['data']['retail_multiplier']=='1.5'
    rollback=client.post(base+'/versions/3/activate',json={'expected_version':4})
    assert rollback.status_code==200,rollback.text
    assert rollback.json()['data']['retail_multiplier']=='2'
