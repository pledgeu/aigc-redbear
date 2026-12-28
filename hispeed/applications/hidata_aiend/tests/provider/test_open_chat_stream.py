"""The internal stream forwards incremental data with pinned DNS and fixed credentials."""
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_aiend.src.controller import open_media_controller as connector
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.shared.providers.open_runtime_protocol import compile_card
from applications.hidata_aiend.tests.provider.test_open_media_connector import isolated_clients, contract


def request_body():
    catalog = compile_card({'name': 'chat-test', 'type': 'chat', 'param_schema': {}})
    return {'connection': {'protocol': 'token6688_runtime_v1', 'task_type': 'text_to_text',
        'base_url': 'https://supplier.example.test', 'upstream_model': 'chat-test',
        'secret_ref': 'HIDATA_OPEN_MEDIA_KEY_TEST', 'catalog': catalog, 'parameter_map': catalog['parameter_map']},
        'payload': {'model': 'chat-test', 'messages': [{'role': 'user', 'content': 'Hello'}]},
        'client_request_id': 'task-chat-one'}


@pytest.mark.parametrize('mode', ['complete', 'incomplete', 'rejected', 'unsubmitted', 'in_band_error', 'oversized'])
def test_internal_sse_contract_and_incomplete_stream_has_no_fake_completion(monkeypatch, contract, mode):
    monkeypatch.setattr(connector, '_address', lambda host: '93.184.216.34')
    seen = []
    def upstream(request):
        seen.append(request)
        assert request.url.path == '/v1/chat/completions'
        assert request.url.host == '93.184.216.34'
        assert request.headers['Host'] == 'supplier.example.test'
        assert request.headers['Authorization'] == 'Bearer upstream-secret'
        assert request.extensions['sni_hostname'] == 'supplier.example.test'
        payload = json.loads(request.content)
        assert payload['stream'] is True and payload['stream_options']['include_usage'] is True
        if mode == 'unsubmitted':
            raise BusinessException('Busy before submitting', 503, submission_rejected=True)
        if mode == 'rejected':
            return httpx.Response(429, json={'error': {'param': 'top_p', 'message': 'private upstream error and key must not escape'}})
        data = 'data: {"choices":[{"index":0,"delta":{"content":"Hello"},"finish_reason":null}]}\n\n'
        if mode == 'in_band_error':
            data += 'data: {"error":{"status":429,"submission_rejected":true}}\n\ndata: [DONE]\n\n'
        if mode == 'oversized':
            data += 'data: ' + 'x' * (1024 * 1024)
        if mode == 'complete':
            data += 'data: {"choices":[],"usage":{"cost_rmb":"0.006","cost_currency":"CNY"}}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=data.encode(), headers={'content-type': 'text/event-stream'})
    original = httpx.Client
    monkeypatch.setattr(connector.httpx, 'Client', lambda **kwargs: original(transport=httpx.MockTransport(upstream), **kwargs))
    app = FastAPI()
    app.include_router(connector.router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    with TestClient(app) as client:
        assert client.post('/internal/open-media/chat/stream', json=request_body()).status_code == 403
        response = client.post('/internal/open-media/chat/stream', json=request_body(), headers={'X-Service-Secret': 'internal-test'})
    assert response.status_code == 200, response.text
    assert len(seen) == 1
    assert 'upstream-secret' not in response.text and 'private upstream' not in response.text
    if mode == 'complete':
        assert 'cost_rmb' in response.text and '[DONE]' in response.text
    elif mode in ('incomplete', 'in_band_error', 'oversized'):
        assert '"submission_rejected":false' in response.text
        assert 'upstream_stream_incomplete' in response.text and '[DONE]' not in response.text
    else:
        assert '"submission_rejected":true' in response.text
        if mode=='rejected':assert '"param":"top_p"' in response.text


def test_split_utf8_crlf_and_decimal_receipt():
    import time
    from applications.hidata_aiend.src.controller.open_chat_controller import event_data, provider_event
    payload = ('data: {"choices":[],\r\ndata: "usage":{"cost_rmb":0.123456789123456789,"note":"好"}}'
               '\r\n\r\ndata: [DONE]\r\n\r\n').encode()

    class Split:
        def iter_bytes(self):
            for byte in payload:
                yield bytes([byte])

    data, done = event_data(Split(), time.monotonic())
    assert done == '[DONE]'
    assert provider_event(data)['usage']['cost_rmb'] == '0.123456789123456789'
