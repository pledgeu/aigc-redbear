"""Lost execution fences must stop paid submissions before crossing the HTTP seam."""
from types import SimpleNamespace
from unittest.mock import Mock
import importlib

import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_generation_provider_failover import (
    execution,
    service,
)

mapper_module = importlib.import_module(service.GenerationMapper.__module__)
real_save_provider_job = service.GenerationMapper.save_provider_job


def test_real_mapper_lost_execution_does_not_fail_or_settle_other_workers_task(monkeypatch, execution):
    """Exercise the real zero-row update path, including its exception handling."""
    task_manager = Mock()
    task_manager.filter.return_value.update.return_value = 0
    monkeypatch.setattr(mapper_module, 'GenerateTask', SimpleNamespace(objects=task_manager))
    monkeypatch.setattr(service.GenerationMapper, 'save_provider_job', real_save_provider_job)
    async_submit = Mock(return_value={'state': 'submitted', 'provider_task_id': 'paid-primary'})
    synchronous_submit = Mock(return_value={'images': []})
    monkeypatch.setattr(service.aiend_client, 'provider_job', async_submit)
    monkeypatch.setattr(service.aiend_client, 'generate', synchronous_submit)

    service.GenerateService.execute_task(execution.task.id)

    task_manager.filter.assert_called_once_with(
        id=execution.task.id, status='processing', started_at=execution.task.started_at,
    )
    async_submit.assert_not_called()
    synchronous_submit.assert_not_called()
    execution.publish.assert_not_called()
    execution.failed.assert_not_called()
    execution.settle.assert_not_called()


@pytest.mark.parametrize('provider', ['wavespeed', 'apiyi'])
def test_lost_initial_submitting_checkpoint_never_calls_paid_endpoint(monkeypatch, execution, provider):
    """Both asynchronous and synchronous initial POSTs require a durable fence."""
    execution.task.model = SimpleNamespace(
        code='gpt-image-2-image-edit', provider=SimpleNamespace(code=provider)
    )
    writes = []

    def lost_claim(pk, job, **kwargs):
        writes.append(job)
        return 0

    monkeypatch.setattr(service.GenerationMapper, 'save_provider_job', lost_claim)
    async_submit = Mock(return_value={'state': 'submitted', 'provider_task_id': 'paid-primary'})
    synchronous_submit = Mock(return_value={'images': []})
    monkeypatch.setattr(service.aiend_client, 'provider_job', async_submit)
    monkeypatch.setattr(service.aiend_client, 'generate', synchronous_submit)

    service.GenerateService.execute_task(execution.task.id)

    assert writes[0]['phase'] == 'submitting'
    async_submit.assert_not_called()
    synchronous_submit.assert_not_called()
    execution.publish.assert_not_called()
    execution.failed.assert_not_called()
    execution.settle.assert_not_called()


def test_lost_backup_ready_checkpoint_does_not_submit_backup(monkeypatch, execution):
    """After a definitive primary rejection, the alternate must be durable first."""
    writes = []
    provider_calls = []

    def checkpoint(pk, job, **kwargs):
        writes.append(job)
        if job.get('phase') == 'ready':
            return 0
        execution.task.result_summary = {'_provider_job': job}
        execution.task.provider_task_id = job.get('provider_task_id')
        return 1

    def provider(request):
        provider_calls.append(request)
        if request['model'].startswith('wavespeed/'):
            raise service.AiendClientError('quota exhausted', 'PROVIDER_BUSY', 429, submission_rejected=True)
        return {'state': 'submitted', 'provider_task_id': 'paid-backup'}

    monkeypatch.setattr(service.GenerationMapper, 'save_provider_job', checkpoint)
    monkeypatch.setattr(service.aiend_client, 'provider_job', provider)
    synchronous_submit = Mock(return_value={'images': []})
    monkeypatch.setattr(service.aiend_client, 'generate', synchronous_submit)

    service.GenerateService.execute_task(execution.task.id)

    assert any(job.get('phase') == 'ready' and job['route']['provider_code'] == 'azure_openai' for job in writes)
    assert [(request['model'], request['action']) for request in provider_calls] == [
        ('wavespeed/gpt-image-2-image-edit', 'submit')
    ]
    synchronous_submit.assert_not_called()
    execution.publish.assert_not_called()
    execution.failed.assert_not_called()
    execution.settle.assert_not_called()


@pytest.mark.parametrize('provider', ['wavespeed', 'apiyi'])
def test_lost_checkpoint_after_paid_submission_stops_without_retry(monkeypatch, execution, provider):
    """A lost fence after acceptance must not turn a paid request into a retry."""
    execution.task.model = SimpleNamespace(
        code='gpt-image-2-image-edit', provider=SimpleNamespace(code=provider),
    )
    task_manager = Mock()
    task_manager.filter.return_value.update.side_effect = [1, 0]
    monkeypatch.setattr(mapper_module, 'GenerateTask', SimpleNamespace(objects=task_manager))
    monkeypatch.setattr(service.GenerationMapper, 'save_provider_job', real_save_provider_job)
    async_submit = Mock(return_value={'state': 'submitted', 'provider_task_id': 'paid-primary'})
    synchronous_submit = Mock(return_value={'images': []})
    monkeypatch.setattr(service.aiend_client, 'provider_job', async_submit)
    monkeypatch.setattr(service.aiend_client, 'generate', synchronous_submit)

    service.GenerateService.execute_task(execution.task.id)

    assert async_submit.call_count + synchronous_submit.call_count == 1
    if provider == 'wavespeed':
        assert async_submit.call_args.args[0]['action'] == 'submit'
        assert async_submit.call_args.args[0]['model'] == 'wavespeed/gpt-image-2-image-edit'
    else:
        assert synchronous_submit.call_args.kwargs['payload']['model'] == 'apiyi/gpt-image-2-image-edit'
    writes = task_manager.filter.return_value.update.call_args_list
    assert [call.kwargs['result_summary']['_provider_job']['phase'] for call in writes] == [
        'submitting', 'polling' if provider == 'wavespeed' else 'completed',
    ]
    execution.publish.assert_not_called()
    execution.failed.assert_not_called()
    execution.settle.assert_not_called()
    execution.success.assert_not_called()


@pytest.mark.parametrize('provider', ['wavespeed', 'apiyi'])
def test_lost_unknown_checkpoint_stops_without_retry_or_refund(monkeypatch, execution, provider):
    """Cover lifecycle and outer reconciliation writes after an ambiguous POST."""
    execution.task.model = SimpleNamespace(
        code='gpt-image-2-image-edit', provider=SimpleNamespace(code=provider),
    )
    task_manager = Mock()
    task_manager.filter.return_value.update.side_effect = [1, 0]
    monkeypatch.setattr(mapper_module, 'GenerateTask', SimpleNamespace(objects=task_manager))
    monkeypatch.setattr(service.GenerationMapper, 'save_provider_job', real_save_provider_job)
    ambiguous = service.AiendClientError('provider request timed out', 'AIEND_ERROR', 504)
    async_submit = Mock(side_effect=ambiguous)
    synchronous_submit = Mock(side_effect=ambiguous)
    monkeypatch.setattr(service.aiend_client, 'provider_job', async_submit)
    monkeypatch.setattr(service.aiend_client, 'generate', synchronous_submit)

    service.GenerateService.execute_task(execution.task.id)

    assert async_submit.call_count + synchronous_submit.call_count == 1
    writes = task_manager.filter.return_value.update.call_args_list
    assert [call.kwargs['result_summary']['_provider_job']['phase'] for call in writes] == [
        'submitting', 'unknown',
    ]
    assert writes[-1].kwargs['error_code'] == 'PROVIDER_SUBMISSION_UNKNOWN'
    execution.publish.assert_not_called()
    execution.failed.assert_not_called()
    execution.settle.assert_not_called()
    execution.success.assert_not_called()
