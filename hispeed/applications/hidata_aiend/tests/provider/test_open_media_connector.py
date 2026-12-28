import socket
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_aiend.src.controller import open_media_controller as connector
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot


@pytest.fixture(autouse=True)
def isolated_clients(monkeypatch):
    pool = connector.MediaClientPool()
    monkeypatch.setattr(connector, '_clients', pool)
    yield pool
    pool.close()


@pytest.fixture
def contract(monkeypatch):
    monkeypatch.setenv('AIEND_INTERNAL_SERVICE_SECRET','internal-test')
    monkeypatch.setenv('HIDATA_OPEN_MEDIA_KEY_TEST','upstream-secret')
    return {'task_type':'text_to_audio','base_url':'https://supplier.example.test/api/v3',
        'upstream_model':'vendor/tts','prompt_field':'text','parameter_map':{'speaker':'voice_id'},
        'secret_ref':'HIDATA_OPEN_MEDIA_KEY_TEST'}


@pytest.mark.parametrize('addresses', [['127.0.0.1'],['10.0.0.1'],['::1'],['64:ff9b::7f00:1'],['93.184.216.34','192.168.0.1']])
def test_dns_rejects_private_mixed_and_transition_addresses(monkeypatch, addresses):
    monkeypatch.setattr(connector.socket,'getaddrinfo',lambda *_,**__: [(0,0,0,'',(ip,443)) for ip in addresses])
    with pytest.raises(BusinessException) as error:
        connector._address('supplier.example.test')
    assert error.value.submission_rejected


def test_request_pins_tls_rejects_redirects_and_never_forwards_to_response_urls(monkeypatch, contract):
    monkeypatch.setattr(connector.socket,'getaddrinfo',lambda *_,**__: [(0,0,0,'',('93.184.216.34',443))])
    seen=[]
    def receive(request):
        seen.append(request)
        assert request.url.host=='93.184.216.34'
        assert request.headers['host']=='supplier.example.test'
        assert request.extensions['sni_hostname']=='supplier.example.test'
        assert request.headers['authorization']=='Bearer upstream-secret'
        return httpx.Response(307,headers={'Location':'https://another.example/steal'})
    actual=httpx.Client
    monkeypatch.setattr(connector.httpx,'Client',lambda **kwargs:actual(transport=httpx.MockTransport(receive),**kwargs))
    with pytest.raises(BusinessException) as error:
        connector._request(MediaConnectionSnapshot(**contract),'POST','/vendor/tts',{'text':'test'})
    assert len(seen)==1 and error.value.status_code==502 and not error.value.submission_rejected
    assert 'upstream-secret' not in str(error.value)


def test_internal_auth_and_rejection_before_transport(monkeypatch,contract):
    app=FastAPI();app.include_router(connector.router);app.add_exception_handler(BusinessException,business_exception_handler)
    calls=[]
    monkeypatch.setattr(connector,'_request',lambda *args: calls.append(args))
    with TestClient(app) as client:
        assert client.post('/internal/open-media/probe',json={'connection':contract}).status_code==403
        headers={'X-Service-Secret':'internal-test'}
        for payload in ({'text':'hello','api_key':'not-allowed'}, {'text':''}):
            result=client.post('/internal/open-media/job',headers=headers,json={'connection':contract,'action':'submit','payload':payload})
            assert result.status_code==422
        bad=client.post('/internal/open-media/job',headers=headers,json={'connection':contract,'action':'poll','provider_task_id':'../models'})
        assert bad.status_code==422
    assert calls==[]


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 422, 429, 500])
@pytest.mark.parametrize("suffix", ["/predictions/paid-1/result", "/v1/tasks/paid-1"])
def test_paid_task_lookup_http_errors_are_never_terminal_failure(monkeypatch, contract, status, suffix):
    monkeypatch.setattr(connector, "_address", lambda _: "93.184.216.34")
    actual = httpx.Client
    monkeypatch.setattr(connector.httpx, "Client", lambda **kwargs: actual(
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json={"error": "lookup unavailable"})), **kwargs))
    with pytest.raises(BusinessException) as error:
        connector._request(MediaConnectionSnapshot(**contract), "GET", suffix)
    assert error.value.status_code == 502 and not error.value.submission_rejected


@pytest.mark.parametrize("status,code,expected", [
    (402, "api_key_quota_exceeded", "PROVIDER_BALANCE_INSUFFICIENT"),
    (402, "other", None), (422, "unsupported_param_combo", None), (503, "api_key_quota_exceeded", None),
])
def test_runtime_rejection_never_mislabels_video_as_music_or_leaks_key(monkeypatch, contract, status, code, expected):
    monkeypatch.setattr(connector, "_address", lambda _: "93.184.216.34")
    conn = MediaConnectionSnapshot(**contract).model_copy(update={"protocol": "token6688_runtime_v1"})
    reply = {"error": {"code": code, "message": "private supplier quota upstream-secret"}}
    actual = httpx.Client
    monkeypatch.setattr(connector.httpx, "Client", lambda **kwargs: actual(
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json=reply)), **kwargs))
    with pytest.raises(BusinessException) as caught:
        connector._request(conn, "POST", "/api/v1/model-runtime/invoke", {"modality": "video"})
    error = caught.value
    assert error.status_code == (502 if status == 503 else status)
    assert error.submission_rejected == (status != 503)
    assert error.provider_error.get("error_code") == expected
    assert "音乐" not in str(error) and "upstream-secret" not in str(error.provider_error) + str(error)
    # An accepted task ID still takes priority over an ambiguous HTTP result.
    reply["task_id"] = "paid-1"
    assert connector._request(conn, "POST", "/api/v1/model-runtime/invoke", {})["task_id"] == "paid-1"


def test_poll_result_identity_and_output_validation(monkeypatch,contract):
    response={'id':'wrong-job','status':'completed','outputs':['https://output.example/a.mp3']}
    monkeypatch.setattr(connector,'_request',lambda *args: response)
    request=connector.JobRequest(connection=contract,action='poll',provider_task_id='job-1')
    with pytest.raises(BusinessException): connector.job(request)
    response.update(id='job-1',outputs=['http://127.0.0.1/private'])
    with pytest.raises(BusinessException): connector.job(request)
    response.update(outputs=['https://output.example/a.mp3','https://output.example/b.mp3'])
    result=connector.job(request).data
    assert len(result['result']['audios'])==2
    assert result['provider_task_id']=='job-1'


def test_submit_checkpoints_id_before_parsing_optional_inline_outputs(monkeypatch, contract):
    monkeypatch.setattr(connector,'_request',lambda *args:{'id':'accepted-1','status':'completed','outputs':None})
    result=connector.job(connector.JobRequest(connection=contract,action='submit',payload={'text':'hello'})).data
    assert result['provider_task_id']=='accepted-1' and result['state']=='submitted'


def test_valid_inline_completion_uses_existing_completed_contract(monkeypatch, contract):
    monkeypatch.setattr(connector, '_request', lambda *args: {
        'id': 'accepted-1', 'status': 'completed', 'outputs': ['https://output.example/a.mp3']})
    result = connector.job(connector.JobRequest(connection=contract, action='submit', payload={'text': 'hello'})).data
    assert result['provider_task_id'] == 'accepted-1'
    assert result['state'] == 'completed'
    assert result['result']['provider_task_id'] == 'accepted-1'
    assert result['result']['audios'] == [{'url': 'https://output.example/a.mp3'}]


@pytest.mark.parametrize('task_type, interval', [('text_to_audio', 2), ('text_to_video', 5)])
def test_poll_interval_depends_on_task_family(monkeypatch, contract, task_type, interval):
    contract['task_type'] = task_type
    monkeypatch.setattr(connector, '_request', lambda *args: {'id': 'accepted-1', 'status': 'processing'})
    submitted = connector.job(connector.JobRequest(connection=contract, action='submit', payload={'text': 'hello'})).data
    polled = connector.job(connector.JobRequest(connection=contract, action='poll', provider_task_id='accepted-1')).data
    assert submitted['poll_after_seconds'] == polled['poll_after_seconds'] == interval


def test_pool_reuses_only_same_host_validated_ip_and_credential(monkeypatch, contract):
    clients = []
    resolutions = []
    seen = []
    address = ['93.184.216.34']

    def resolve(host):
        resolutions.append(host)
        return address[0]

    def receive(request):
        seen.append((request.url.host, request.headers['host'], request.extensions['sni_hostname'],
                     request.headers['authorization']))
        return httpx.Response(200, json={'code': 200, 'data': []})

    actual = httpx.Client

    def create(**kwargs):
        assert kwargs['follow_redirects'] is False and kwargs['trust_env'] is False
        client = actual(transport=httpx.MockTransport(receive), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(connector.httpx, 'Client', create)
    monkeypatch.setattr(connector, '_address', resolve)
    conn = MediaConnectionSnapshot(**contract)
    connector._request(conn, 'GET', '/models')
    connector._request(conn, 'GET', '/models')
    assert len(clients) == 1 and len(resolutions) == 2
    monkeypatch.setenv('HIDATA_OPEN_MEDIA_KEY_TEST', 'rotated-secret')
    connector._request(conn, 'GET', '/models')
    assert len(clients) == 2
    address[0] = '93.184.216.35'
    connector._request(conn, 'GET', '/models')
    assert len(clients) == 3
    other = conn.model_copy(update={'base_url': 'https://another.example.test/api/v3'})
    connector._request(other, 'GET', '/models')
    assert len(clients) == 4
    assert seen[-1] == ('93.184.216.35', 'another.example.test', 'another.example.test', 'Bearer rotated-secret')


def test_pool_rejects_excess_active_origins_then_evicts_idle_client(monkeypatch):
    clients = []
    actual = httpx.Client

    def create(**kwargs):
        client = actual(transport=httpx.MockTransport(lambda request: httpx.Response(200)), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(connector.httpx, 'Client', create)
    pool = connector.MediaClientPool(maximum=1)
    with pool.lease('first.example', '93.184.216.34', 'key-a') as first:
        with pytest.raises(BusinessException) as error:
            with pool.lease('second.example', '93.184.216.34', 'key-b'):
                pytest.fail('busy pool admitted another origin')
        assert error.value.submission_rejected and not first.is_closed
    with pool.lease('second.example', '93.184.216.34', 'key-b') as second:
        assert first.is_closed and not second.is_closed
    pool.close()
    assert second.is_closed


def test_reused_client_cannot_bypass_new_dns_validation(monkeypatch, contract):
    address = ['93.184.216.34']
    monkeypatch.setattr(connector.socket, 'getaddrinfo', lambda *_, **__: [(0, 0, 0, '', (address[0], 443))])
    calls = []
    actual = httpx.Client

    def receive(request):
        calls.append(request)
        return httpx.Response(200, json={'code': 200, 'data': []})

    monkeypatch.setattr(connector.httpx, 'Client', lambda **kwargs: actual(transport=httpx.MockTransport(receive), **kwargs))
    conn = MediaConnectionSnapshot(**contract)
    connector._request(conn, 'GET', '/models')
    address[0] = '127.0.0.1'
    with pytest.raises(BusinessException):
        connector._request(conn, 'GET', '/models')
    assert len(calls) == 1


def test_router_shutdown_closes_reusable_clients(monkeypatch, contract):
    clients = []
    actual = httpx.Client

    def create(**kwargs):
        client = actual(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
            'code': 200, 'data': [{'model_id': 'vendor/tts', 'type': 'text-to-audio'}]})), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(connector.httpx, 'Client', create)
    monkeypatch.setattr(connector, '_address', lambda _: '93.184.216.34')
    app = FastAPI()
    app.include_router(connector.router)
    with TestClient(app) as client:
        response = client.post('/internal/open-media/probe', headers={'X-Service-Secret': 'internal-test'},
                               json={'connection': contract})
        assert response.status_code == 200 and not clients[0].is_closed
    assert clients[0].is_closed


def test_retired_client_close_failure_releases_replacement_lease(monkeypatch, caplog):
    closed = []

    class Client:
        def __init__(self, **kwargs):
            self.number = len(created)
            created.append(self)

        def close(self):
            closed.append(self.number)
            raise RuntimeError('private-supplier-token')

    created = []
    monkeypatch.setattr(connector.httpx, 'Client', Client)
    pool = connector.MediaClientPool(maximum=1)
    with pool.lease('first.example', '93.184.216.34', 'key-a'):
        pass
    with pool.lease('second.example', '93.184.216.34', 'key-b') as second:
        assert second.number == 1
    # The replacement can be retired after its lease ends, even though closing
    # the first client failed before the replacement request began.
    with pool.lease('third.example', '93.184.216.34', 'key-c') as third:
        assert third.number == 2
    pool.close()
    assert closed == [0, 1, 2]
    assert not pool._entries
    assert 'private-supplier-token' not in caplog.text


def test_pool_shutdown_attempts_every_client_when_close_fails(monkeypatch, caplog):
    closed = []

    class Client:
        def __init__(self, **kwargs):
            self.number = len(created)
            created.append(self)

        def close(self):
            closed.append(self.number)
            if self.number == 0:
                raise RuntimeError('private-supplier-token')

    created = []
    monkeypatch.setattr(connector.httpx, 'Client', Client)
    pool = connector.MediaClientPool(maximum=2)
    with pool.lease('first.example', '93.184.216.34', 'key-a'):
        pass
    with pool.lease('second.example', '93.184.216.34', 'key-b'):
        pass
    pool.close()
    pool.close()
    assert closed == [0, 1]
    assert not pool._entries
    assert 'private-supplier-token' not in caplog.text
