"""Replay RayiX errors through transport, HTTP and durable job boundaries."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from starlette.requests import Request

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.rayix.rayix_video import RayixVideo
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.hidata_common_backend.src.config import aiend_client as client
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import advance_provider_job


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setattr(settings, 'RAYIX_API_KEY', 'test-key')
    monkeypatch.setattr(settings, 'RAYIX_ENDPOINT', 'https://example.invalid')
    call = Mock()
    monkeypatch.setattr(httpx, 'request', call)
    return call


@pytest.mark.asyncio
@pytest.mark.parametrize('code', [
    'member_product_not_authorized', 'member_key_invalid',
    'member_disabled', 'member_key_not_enabled',
])
async def test_explicit_authorization_rejection_survives_http_without_unknown_job(monkeypatch, transport, code):
    transport.return_value = httpx.Response(500, json={'error': {'code': code, 'message': code}})
    with pytest.raises(BusinessException) as caught:
        RayixVideo()._request('POST', RayixVideo.PATH, json={})
    response = await business_exception_handler(
        Request({'type': 'http', 'method': 'POST', 'path': '/internal/provider-jobs', 'headers': []}), caught.value)
    body = json.loads(response.body)
    assert body['data'] == {'submission_rejected': True}
    monkeypatch.setattr(client.requests, 'post', lambda **kw:
        SimpleNamespace(ok=False, status_code=response.status_code, json=lambda: body))
    persist = Mock()
    with pytest.raises(client.AiendClientError) as rejected:
        advance_provider_job(family='video', model='rayix/rayix-seedance-2-0', payload={}, saved={},
            call=lambda _: client.aiend_client._post('/internal/provider-jobs', {}), persist=persist)
    assert rejected.value.submission_rejected is True
    assert rejected.value.status_code == 424
    assert all(call.args[0]['phase'] != 'unknown' for call in persist.call_args_list)
    transport.assert_called_once()


@pytest.mark.parametrize('payload', [
    {'task_id': 'possibly-accepted', 'error': {'code': 'member_product_not_authorized'}},
    {'data': {'id': 'possibly-accepted'}, 'error': {'code': 'member_product_not_authorized'}},
])
def test_authorization_error_with_acceptance_evidence_remains_uncertain(transport, payload):
    transport.return_value = httpx.Response(500, json=payload)
    with pytest.raises(BusinessException) as caught:
        RayixVideo()._request('POST', RayixVideo.PATH, json={})
    assert caught.value.submission_rejected is False
    assert not caught.value.provider_error.get('submission_rejected')


def test_authorization_envelope_with_native_job_id_resumes_that_job(transport):
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    _, context = VideoFactory().get_model('rayix/rayix-seedance-2-0')
    transport.side_effect = [
        httpx.Response(500, json={'id': 'possibly-accepted',
                                 'error': {'code': 'member_product_not_authorized'}}),
        httpx.Response(200, json={'id': 'possibly-accepted', 'status': 'succeeded',
                                 'content': {'video_url': 'https://example.com/video.mp4'}}),
    ]
    adapter = RayixVideo()
    job = adapter.submit_job(VideoGenerateRequest(model='rayix-seedance-2-0', prompt='A blue ball',
                                                  duration=4, resolution='480p'), context)
    assert job.provider_task_id == 'possibly-accepted'
    result = adapter.poll_job(job.provider_task_id, job.provider_state, context)
    assert result.state == 'completed'
    assert result.provider_task_id == 'possibly-accepted'
    assert [call.args[0] for call in transport.call_args_list] == ['POST', 'GET']


@pytest.mark.parametrize('http_status', [200, 400, 500])
@pytest.mark.parametrize('status', ['failed', 'expired', 'cancelled', 'canceled'])
def test_failed_task_with_error_object_is_terminal(transport, http_status, status):
    transport.return_value = httpx.Response(http_status, json={
        'id': 'existing-job', 'status': status,
        'error': {'code': 'sensitive_retry_error', 'message': 'Failed to sync the material or resubmit the task'},
    })
    with pytest.raises(BusinessException) as caught:
        RayixVideo().poll_job('existing-job', {}, None)
    assert caught.value.status_code == 422
    assert caught.value.provider_error['terminal'] is True
    assert caught.value.provider_error['provider_task_id'] == 'existing-job'
    assert caught.value.provider_error['provider_error_code'] == 'sensitive_retry_error'
    transport.assert_called_once()
    assert transport.call_args.args[0] == 'GET'


@pytest.mark.parametrize('payload', [
    {'id': 'different-job', 'status': 'failed', 'error': {'code': 'sensitive_retry_error'}},
    {'error': {'code': 'sensitive_retry_error'}},
    {'id': 'existing-job', 'status': 'running', 'error': {'code': 'temporarily_unavailable'}},
])
def test_unbound_or_transient_errors_never_terminate_task(transport, payload):
    transport.return_value = httpx.Response(500, json=payload)
    with pytest.raises(BusinessException) as caught:
        RayixVideo().poll_job('existing-job', {}, None)
    assert not caught.value.provider_error.get('terminal')
    assert caught.value.status_code != 422


@pytest.mark.asyncio
async def test_asset_rejection_survives_http_and_waits_before_retry(monkeypatch, transport):
    transport.return_value = httpx.Response(400, json={'error': {
        'code': 'InvalidParameter', 'message': 'The asset is still processing and is not available yet.',
    }})
    with pytest.raises(BusinessException) as caught:
        RayixVideo()._request('POST', RayixVideo.PATH, json={})
    response = await business_exception_handler(
        Request({'type': 'http', 'method': 'POST', 'path': '/internal/provider-jobs', 'headers': []}), caught.value)
    body = json.loads(response.body)
    monkeypatch.setattr(client.requests, 'post', lambda **kw:
        SimpleNamespace(ok=False, status_code=response.status_code, json=lambda: body))
    persist = Mock()
    assert advance_provider_job(family='video', model='rayix/rayix-seedance-2-0', payload={}, saved={},
        call=lambda _: client.aiend_client._post('/internal/provider-jobs', {}), persist=persist) is None
    saved = persist.call_args.args[0]
    assert saved['phase'] == 'asset_preparing'
    assert persist.call_args.kwargs == {'defer': True}
    # A worker restart must retain the deadline, and an expired wait must end.
    saved['asset_wait_started_at'] = 1
    call = Mock()
    with pytest.raises(client.AiendClientError, match='素材准备超过'):
        advance_provider_job(family='video', model='rayix/rayix-seedance-2-0', payload={}, saved=saved,
            call=call, persist=Mock())
    call.assert_not_called()


def test_asset_wait_does_not_submit_early_and_preserves_deadline(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import provider_job_lifecycle as jobs
    monkeypatch.setattr(jobs.time, 'time', lambda: 101)
    saved = {'phase': 'asset_preparing', 'asset_wait_started_at': 100, 'asset_retry_at': 105}
    call, persist = Mock(), Mock()
    args = dict(family='video', model='rayix/rayix-seedance-2-0', payload={}, saved=saved, call=call, persist=persist)
    assert advance_provider_job(**args) is None
    call.assert_not_called()
    assert persist.call_args.args[0] == saved
    monkeypatch.setattr(jobs.time, 'time', lambda: 106)
    call.side_effect = client.AiendClientError('pending', status_code=409, submission_rejected=True, asset_preparing=True)
    assert advance_provider_job(**args) is None
    assert persist.call_args.args[0]['asset_wait_started_at'] == 100
    call.assert_called_once()
    call.side_effect = None
    call.return_value = {'state':'submitted', 'provider_task_id':'accepted'}
    assert advance_provider_job(**args) is None
    assert persist.call_args.args[0]['provider_task_id'] == 'accepted'


@pytest.mark.parametrize('model,rejected,preparing', [
    ('rayix/rayix-seedance-2-0', False, True),
    ('rayix/rayix-seedance-2-0', False, False),
    ('other/model', True, True),
])
def test_generic_conflicts_do_not_retry_as_asset_wait(model, rejected, preparing):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import ProviderSubmissionUnknown
    call = Mock(side_effect=client.AiendClientError('conflict', status_code=409,
        submission_rejected=rejected, asset_preparing=preparing))
    persist = Mock()
    with pytest.raises((client.AiendClientError, ProviderSubmissionUnknown)):
        advance_provider_job(family='video', model=model, payload={}, saved={}, call=call, persist=persist)
    assert all(item.args[0]['phase'] != 'asset_preparing' for item in persist.call_args_list)
    call.assert_called_once()
