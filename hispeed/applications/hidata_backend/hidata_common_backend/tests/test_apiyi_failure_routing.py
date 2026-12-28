from unittest.mock import Mock
import pytest
from applications.hidata_backend.hidata_common_backend.tests.test_generation_provider_failover import execution
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from applications.hidata_backend.hidata_common_backend.src.utils.provider_failure_diagnostics import submission_failure_reason

@pytest.mark.parametrize('code', ['INPUT_CONTENT_POLICY_VIOLATION','OUTPUT_CONTENT_POLICY_VIOLATION','PROVIDER_NO_IMAGE'])
def test_completed_apiyi_failure_never_reissues_paid_request(monkeypatch, execution, code):
    execution.task.model = execution.models[2]
    message = f'API易已返回失败（错误码：{code}）'
    call = Mock(side_effect=service.AiendClientError(message, 'AIEND_HTTP_422', 422))
    monkeypatch.setattr(service.aiend_client, 'generate', call)
    other = Mock(side_effect=AssertionError('Must not switch providers'))
    monkeypatch.setattr(service.aiend_client, 'provider_job', other)
    service.GenerateService.execute_task(1)
    assert call.call_count == 1
    other.assert_not_called()
    execution.failed.assert_called_once()
    assert execution.failed.call_args.kwargs['error_code'] == code


def test_unknown_transport_retains_reason_but_never_raw_exception(monkeypatch, execution):
    execution.task.model = execution.models[2]
    call = Mock(side_effect=service.AiendClientError('API易等待响应超时，无法确认生成结果，已停止自动重复提交', 'AIEND_HTTP_424', 424))
    monkeypatch.setattr(service.aiend_client, 'generate', call)
    service.GenerateService.execute_task(1)
    assert call.call_count == 1
    assert 'API易等待响应超时' in execution.failed.call_args.kwargs['error_message']
    assert execution.failed.call_args.kwargs['error_code'] == 'PROVIDER_SUBMISSION_UNKNOWN'
    assert submission_failure_reason(service.AiendClientError('secret prompt https://example.com/private?key=secret')) == ''


def test_earlier_quota_evidence_survives_fallback_timeout(monkeypatch, execution):
    execution.task.result_summary = {'_provider_job': {'phase': 'polling', 'provider_task_id': 'ws-task'}}
    execution.task.provider_task_id = 'ws-task'
    # WaveSpeed fails, the intermediate route rejects, APIyi then times out.
    monkeypatch.setattr(service.aiend_client, 'provider_job', Mock(side_effect=[
        service.AiendClientError('供应商余额不足', status_code=422, terminal_task_id='ws-task'),
        service.AiendClientError('balance', status_code=402),
    ]))
    call = Mock(side_effect=service.AiendClientError('API易等待响应超时', 'AIEND_HTTP_424', 424))
    monkeypatch.setattr(service.aiend_client, 'generate', call)
    service.GenerateService.execute_task(1)
    message = execution.failed.call_args.kwargs['error_message']
    assert '此前 wavespeed：供应商余额或额度不足' in message
    assert 'API易等待响应超时' in message
    assert call.call_count == 1
    assert len(execution.task.result_summary['_provider_job']['route']['failure_history']) == 2
