"""Use real route selection, request construction and AIEND response decoding."""
from types import SimpleNamespace
from unittest.mock import Mock
import requests
import pytest
from applications.hidata_backend.hidata_common_backend.tests.test_generation_provider_failover import execution
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service as policies
from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
from applications.hidata_backend.hidata_common_backend.src.service import model_route_runtime as runtime


def configure(monkeypatch, execution):
    task=execution.task
    monkeypatch.setattr(runtime.redis_util, 'ttl', lambda key: 0)
    monkeypatch.setattr(runtime.redis_util, 'set_if_absent', lambda *args: True)
    task.params={'size':'1k','ratio':'1:1','quality':'medium'}
    task.input_files=[{'role':'reference_image','public_url':'https://example.invalid/reference.png'}]
    task.prompt='A blue mug'; task.negative_prompt=None; task.started_at=None
    policy=policies.ProviderPolicy(enabled_provider_codes=['wavespeed','azure_openai'], primary_provider_code='wavespeed', strategy='priority')
    monkeypatch.setattr(policies,'read_provider_policy',lambda family='image2':policy)
    monkeypatch.setattr(policies,'read_access',lambda code:policies.ModelAccess())
    monkeypatch.setattr(policies,'select_fallback_model',execution.fallback)
    monkeypatch.setattr(AiMapper,'get_enabled_model_by_code',{m.code:m for m in execution.models[:2]}.get)
    monkeypatch.setattr(service.GenerateService,'_build_aiend_payload',execution.build_payload)
    return task


def response(payload,status=200):
    import json
    res=requests.Response(); res.status_code=status; res._content=json.dumps(payload).encode()
    return res


def test_explicit_rejection_inside_http200_reaches_backup_submit(monkeypatch, execution):
    task=configure(monkeypatch,execution)
    calls=[]
    def post(url,**kwargs):
        request=kwargs['json']; calls.append(request)
        if len(calls)==1:
            return response({'success':False,'code':503,'message':'Supplier overloaded before acceptance','data':{'submission_rejected':True}})
        return response({'success':True,'code':200,'data':{'state':'submitted','provider_task_id':'backup-paid-id'}})
    monkeypatch.setattr(requests,'post',post)
    service.GenerateService._advance_routed_generation(task)
    assert [call['model'] for call in calls]==['wavespeed/gpt-image-2-image-edit','azure_openai/azure-gpt-image-2-image-edit']
    assert calls[1]['payload']['images']==['https://example.invalid/reference.png']
    assert task.provider_task_id=='backup-paid-id'
    assert task.model.provider.code=='wavespeed'


def test_priority_failure_cools_route_and_next_task_uses_backup(monkeypatch,execution):
    task=configure(monkeypatch,execution)
    cooldown=Mock(return_value=True)
    monkeypatch.setattr(runtime.redis_util,'set_if_absent',cooldown)
    runtime.record_route_failure(task.model.code,'wavespeed',service.AiendClientError('busy',status_code=429))
    cooldown.assert_called_once()
    monkeypatch.setattr(runtime,'cooldown_remaining',lambda family,mode,provider:60 if provider=='wavespeed' else 0)
    selected=policies.select_initial_execution_model(7,task.model,lambda candidate:True)
    assert selected.provider.code=='azure_openai'


@pytest.mark.parametrize('status,code', [(422, 'INPUT_CONTENT_POLICY_VIOLATION'), (200, 'INVALID_PARAMETER')])
def test_structured_terminal_error_survives_actual_aiend_handler(monkeypatch, execution, status, code):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
    task = configure(monkeypatch, execution)
    app = FastAPI()
    calls = []
    @app.post('/internal/provider-jobs')
    def submit(body: dict):
        calls.append(body['model'])
        raise BusinessException('Provider rejected request', status_code=status, code=422,
                                provider_error={'error_code': code, 'raw_error': 'must-not-be-forwarded'},
                                submission_rejected=True)
    app.add_exception_handler(BusinessException, business_exception_handler)
    with TestClient(app) as client:
        def post(url, **kwargs):
            res = client.post('/internal/provider-jobs', json=kwargs['json'])
            assert 'must-not-be-forwarded' not in res.text
            return response(res.json(), res.status_code)
        monkeypatch.setattr(requests, 'post', post)
        with pytest.raises(service.AiendClientError) as error:
            service.GenerateService._advance_routed_generation(task)
    assert error.value.error_code == code
    assert calls == ['wavespeed/gpt-image-2-image-edit']


@pytest.mark.parametrize('status', [200, 503])
def test_ambiguous_failure_does_not_submit_backup(monkeypatch, execution, status):
    task = configure(monkeypatch, execution)
    post = Mock(return_value=response({'success': False, 'code': 503, 'message': 'Unknown outcome'}, status))
    monkeypatch.setattr(requests, 'post', post)
    with pytest.raises(service.ProviderSubmissionUnknown):
        service.GenerateService._advance_routed_generation(task)
    assert post.call_count == 1


@pytest.mark.parametrize('status', [402, 429, 503])
def test_confirmed_primary_failure_calls_backup_once(monkeypatch, execution, status):
    task = configure(monkeypatch, execution)
    post = Mock(side_effect=[
        response({'success': False, 'code': status, 'message': 'Provider unavailable',
                  'data': {'submission_rejected': True}}, status),
        response({'success': True, 'code': 200, 'data': {'state': 'submitted', 'provider_task_id': 'backup-id'}}),
    ])
    monkeypatch.setattr(requests, 'post', post)
    service.GenerateService._advance_routed_generation(task)
    assert [call.kwargs['json']['model'] for call in post.call_args_list] == [
        'wavespeed/gpt-image-2-image-edit', 'azure_openai/azure-gpt-image-2-image-edit']
    assert task.provider_task_id == 'backup-id'


@pytest.mark.parametrize('message', [
    'InvalidParameter.TaskTypeConstraint',
    'reference video duration 2000 ms out of range [3000, 15000] ms',
])
def test_invalid_parameters_do_not_call_another_paid_provider(monkeypatch, execution, message):
    task = configure(monkeypatch, execution)
    post = Mock(return_value=response({'success': False, 'code': 422, 'message': message}, 422))
    monkeypatch.setattr(requests, 'post', post)
    with pytest.raises(service.AiendClientError):
        service.GenerateService._advance_routed_generation(task)
    assert post.call_count == 1
