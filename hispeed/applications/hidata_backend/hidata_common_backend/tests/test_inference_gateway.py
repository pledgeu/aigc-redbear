"""Offline cross-layer checks for request correlation and non-replayable submissions."""
import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from applications.shared.observability.logging_config import RequestContextFilter, current_request_id
from applications.shared.observability.request_logging import RequestLoggingMiddleware
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError, aiend_client
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.controller import open_platform_controller as api
from applications.hidata_backend.hidata_common_backend.src.utils.exception import request_validation_exception_handler


def test_gateway_ids_correlate_stream_and_error_without_logging_inputs(caplog):
    app = FastAPI()
    app.add_middleware(RequestLoggingMiddleware, service_name='test')
    app.include_router(api.public_router)
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    seen = []

    @app.get('/demo/{item}')
    async def demo(item: int):
        async def stream():
            seen.append(current_request_id())
            yield 'data: ok\n\n'
        return StreamingResponse(stream())

    before = current_request_id()
    with TestClient(app) as client, caplog.at_level(logging.INFO, logger='hidata.request'):
        trace = 'af' * 16
        response = client.get('/demo/3456837?signature=private', headers={'X-Request-ID': trace})
        assert seen == [trace] and response.headers['X-Request-ID'] == trace
        assert client.get('/demo/private-path', headers={'user-agent': 'private-agent'}).status_code == 422
        rejected = client.get('/api/open/v1/models?cursor=private', headers={'X-Request-ID': 'private-id'})
        assert rejected.status_code == 401
        identifier = rejected.json()['error']['request_id']
        assert identifier == rejected.headers['X-Request-ID'] and len(identifier) == 32
        assert current_request_id() == before
    records = [record for record in caplog.records if record.name.startswith('hidata.')]
    assert any(record.path == '/demo/{item}' and record.headers_ms <= record.elapsed_ms
               for record in records if record.name == 'hidata.request')
    assert 'private' not in str([vars(record) for record in records])
    assert '3456837' not in str([vars(record) for record in records])


@pytest.mark.parametrize('logger', ['uvicorn.access', 'httpx', 'httpcore.http11'])
def test_transport_access_lines_do_not_duplicate_sensitive_urls(logger):
    record = logging.LogRecord(logger, logging.INFO, __file__, 0, 'GET /?token=private', (), None)
    assert not RequestContextFilter().filter(record)


def test_internal_redirect_is_not_success_rejection_or_second_submission(monkeypatch):
    calls = []

    def redirect(**kwargs):
        calls.append(kwargs)
        assert not kwargs['allow_redirects']
        assert not any(kwargs['proxies'].values())
        return SimpleNamespace(ok=True, status_code=307)

    monkeypatch.setattr('requests.post', redirect)
    with pytest.raises(AiendClientError) as raised:
        aiend_client._post('/internal/open-media/job', {'action': 'submit'}, 'test')
    assert len(calls) == 1 and not raised.value.submission_rejected and not raised.value.failover_allowed
    assert raised.value.error_code == 'AIEND_REDIRECT'


def test_unkeyed_gateway_error_never_invites_automatic_paid_retry(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service
    app = FastAPI()
    app.include_router(api.public_router)
    app.dependency_overrides[api.by_key] = lambda: object()

    def closed(*args):
        raise ConnectionError('private')

    monkeypatch.setattr(open_chat_service, 'create', closed)
    with TestClient(app) as client:
        response = client.post('/api/open/v1/chat/completions', json={'model': 'fixture',
            'messages': [{'role': 'user', 'content': 'hello'}]})
        assert response.status_code == 500 and response.headers['x-should-retry'] == 'false'
        assert not response.json()['error']['retryable'] and 'private' not in response.text


def test_read_only_quote_remains_retryable_on_service_interruption(monkeypatch):
    app = FastAPI()
    app.include_router(api.public_router)
    app.dependency_overrides[api.by_key] = lambda: object()

    def unavailable(*args):
        raise ConnectionError()

    monkeypatch.setattr(api.service, 'quote', unavailable)
    with TestClient(app) as client:
        response = client.post('/api/open/v1/quotes', json={'model': 'fixture', 'prompt': 'test'})
        assert response.status_code == 500 and 'x-should-retry' not in response.headers
        assert response.json()['error']['retryable']
