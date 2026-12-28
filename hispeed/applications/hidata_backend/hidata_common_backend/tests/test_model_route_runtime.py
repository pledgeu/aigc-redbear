"""Routing with a real isolated Redis, including parallel worker allocations."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import shutil
import socket
import subprocess
import time

_socket_connect = socket.socket.connect

import pytest
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service as policies
from applications.hidata_backend.hidata_common_backend.src.service import model_route_runtime as runtime
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import RedisUtil, RedisUtilError
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.model_display import model_display_name


@pytest.fixture
def isolated_redis(monkeypatch, tmp_path):
    binary = shutil.which('redis-server')
    if not binary:
        pytest.skip('redis-server is required for the concurrent routing integration test')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    def isolated_connect(sock, address):
        assert address == ('127.0.0.1', port), 'Only the isolated Redis endpoint is allowed'
        return _socket_connect(sock, address)
    monkeypatch.setattr(socket.socket, 'connect', isolated_connect)
    proc = subprocess.Popen([binary, '--bind', '127.0.0.1', '--port', str(port), '--save', '', '--appendonly', 'no', '--dir', str(tmp_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    redis = RedisUtil(host='127.0.0.1', port=port, db=0, username='', password='', key_prefix='route-tests', socket_timeout=.2, socket_connect_timeout=.2)
    try:
        for _ in range(50):
            try:
                if redis.ping():
                    break
            except RedisUtilError:
                time.sleep(.02)
        else:
            pytest.fail('isolated Redis did not start')
        monkeypatch.setattr(runtime, 'redis_util', redis)
        yield redis
    finally:
        redis.client.close()
        proc.terminate()
        proc.wait(timeout=5)


def model(provider):
    return SimpleNamespace(code=provider + '-model', provider=SimpleNamespace(code=provider))


def test_parallel_workers_share_balanced_cursor_and_mode_isolation(isolated_redis):
    candidates = [model('a'), model('b'), model('c')]
    with ThreadPoolExecutor(max_workers=12) as workers:
        selections = list(workers.map(lambda _: runtime.order_candidates('image2', 0, candidates, rotate=True)[0].provider.code, range(120)))
    assert Counter(selections) == {'a': 40, 'b': 40, 'c': 40}
    assert runtime.order_candidates('image2', 1, candidates, rotate=True)[0].provider.code == 'a'


def test_cooldown_skip_exhaustion_expiry_and_changed_pool(isolated_redis):
    candidates = [model('a'), model('b')]
    key = runtime.cooldown_key('image2', 0, 'a')
    isolated_redis.set(key, '1', 60)
    assert runtime.order_candidates('image2', 0, candidates, rotate=True) == [candidates[1]]
    isolated_redis.set(runtime.cooldown_key('image2', 0, 'b'), '1', 60)
    assert runtime.order_candidates('image2', 0, candidates, rotate=True) == []
    isolated_redis.delete(key)
    assert runtime.order_candidates('image2', 0, candidates, rotate=True) == [candidates[0]]


def test_redis_outage_uses_priority_without_local_rotation(monkeypatch):
    monkeypatch.setattr(runtime.redis_util, 'ttl', lambda _: (_ for _ in ()).throw(RedisUtilError('offline')))
    candidates = [model('a'), model('b')]
    assert runtime.order_candidates('image2', 0, candidates, rotate=True) == candidates


@pytest.fixture
def catalog(monkeypatch, isolated_redis):
    items = [SimpleNamespace(code=code, provider=SimpleNamespace(code=provider, status=1))
             for provider, code in [('huoshanfangzhou', 'doubao-seedance-2-0'), ('rayix', 'rayix-seedance-2-0')]]
    policy = policies.ProviderPolicy(enabled_provider_codes=['huoshanfangzhou', 'rayix'], primary_provider_code='huoshanfangzhou', strategy='round_robin')
    monkeypatch.setattr(policies, 'read_provider_policy', lambda family='seedance2.0': policy)
    monkeypatch.setattr(policies, 'read_access', lambda code: policies.ModelAccess())
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    monkeypatch.setattr(AiMapper, 'get_enabled_model_by_code', {m.code: m for m in items}.get)
    return items


def test_quotes_do_not_consume_rotation_and_initial_task_identity_is_stable(catalog):
    primary = catalog[0]
    for _ in range(4):
        assert policies.select_generation_model(7, primary.code) is primary
    results = [policies.select_initial_execution_model(7, primary, lambda _: True) for _ in range(4)]
    assert results == [*catalog, *catalog]
    assert primary.provider.code == 'huoshanfangzhou'


def test_acl_and_compatibility_filter_before_allocation(catalog, monkeypatch):
    primary, backup = catalog
    for _ in range(3):
        assert policies.select_initial_execution_model(7, primary, lambda c: c is primary) is primary
    monkeypatch.setattr(policies, 'read_access', lambda code: policies.ModelAccess(hidden_user_ids=[7]) if code == backup.code else policies.ModelAccess())
    assert policies.select_initial_execution_model(7, primary, lambda _: True) is primary
    assert policies.select_fallback_model(7, primary.code, [primary.provider.code]) is None
    with pytest.raises(BusinessException, match='没有兼容'):
        policies.select_initial_execution_model(7, primary, lambda _: False)


def test_failure_cools_channel_not_user_errors(catalog, isolated_redis):
    primary = catalog[0]
    runtime.record_route_failure(primary.code, primary.provider.code, SimpleNamespace(status_code=429, error_code='BUSY'))
    assert runtime.cooldown_remaining('seedance2.0', 0, primary.provider.code) > 0
    assert policies.select_initial_execution_model(7, primary, lambda _: True) is catalog[1]
    runtime.record_route_failure(catalog[1].code, 'rayix', SimpleNamespace(status_code=503, error_code='CONTENT_POLICY_VIOLATION'))
    assert runtime.cooldown_remaining('seedance2.0', 0, 'rayix') == 0


@pytest.mark.parametrize('changes', [{'strategy': 'random'}, {'cooldown_seconds': -1}, {'cooldown_seconds': 3601}, {'cooldown_seconds': 1.5}])
def test_reject_invalid_policy(changes):
    with pytest.raises(ValidationError):
        policies.ProviderPolicy(enabled_provider_codes=['a'], primary_provider_code='a', **changes)


@pytest.mark.parametrize('name,expected', [
    ('Image2', 'Image2'), ('Hi Image2', 'Image2'), ('HiImage2', 'Image2'),
    ('Hi Hi Image2', 'Image2'), ('Higgsfield', 'Higgsfield'),
    ('HiSpeed seedance2.5', 'HiSpeed seedance2.5'), ('', ''),
])
def test_display_prefix_removal_is_idempotent(name, expected):
    assert model_display_name(name) == expected
    assert model_display_name(expected) == expected


def test_runtime_request_compatibility_rejects_resolution_assets_and_dropped_params():
    from applications.hidata_backend.hidata_common_backend.src.service.model_route_compatibility import route_preserves_request
    primary = SimpleNamespace(code='minimax-h3', provider=SimpleNamespace(code='minimax'))
    alternate = SimpleNamespace(code='rayix-minimax-h3', provider=SimpleNamespace(code='rayix'))
    task = SimpleNamespace(model=primary, task_type='text_to_video', params={}, input_files=[])
    assert not route_preserves_request(task, alternate, lambda task: {'model':task.model.code, 'resolution':'2k'})
    assert route_preserves_request(task, alternate, lambda task: {'model':task.model.code, 'resolution':'768p'})
    assert not route_preserves_request(task, alternate, lambda task: {'model':task.model.code, 'images':['asset://portrait']})
    assert not route_preserves_request(task, alternate, lambda task: {'model':task.model.code, 'duration':5 if task.model is primary else 6})
