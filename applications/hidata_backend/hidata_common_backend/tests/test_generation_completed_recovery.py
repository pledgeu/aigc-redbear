# ruff: noqa: E402
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import (
    generation_service as service,
)


def test_local_output_failure_after_durable_provider_success_never_refunds(monkeypatch):
    task = SimpleNamespace(
        id=1,
        user_id=1,
        task_id="canonical-1",
        task_type="text_to_image",
        model=SimpleNamespace(
            code="hy-image-3-0", provider=SimpleNamespace(code="tencent_tokenhub")
        ),
        result_summary={},
        provider_task_id=None,
    )
    monkeypatch.setattr(service, "close_old_connections", lambda: None)
    monkeypatch.setattr(service.connections, "close_all", lambda: None)
    monkeypatch.setattr(
        service.GenerationMapper,
        "claim_task_for_execution",
        lambda **kwargs: setattr(task, "started_at", kwargs["claim_started_at"]) or 1,
    )
    monkeypatch.setattr(service.GenerationMapper, "get_task_by_id", lambda pk: task)
    monkeypatch.setattr(
        service.GenerateService, "_build_aiend_payload", lambda task: {}
    )
    monkeypatch.setattr(
        service,
        "advance_provider_job",
        lambda **kwargs: {"images": [{"url": "https://example.com/output.png"}]},
    )
    monkeypatch.setattr(
        service.GenerateService,
        "_save_aiend_outputs",
        Mock(side_effect=RuntimeError("local storage unavailable")),
    )
    monkeypatch.setattr(service.transaction, "atomic", nullcontext)
    monkeypatch.setattr(
        service.GenerationMapper, "lock_execution_claim", lambda *args: True
    )
    monkeypatch.setattr(
        service.GenerationMapper, "delete_task_outputs", lambda **kwargs: 0
    )
    failed = Mock()
    monkeypatch.setattr(service.GenerateService, "_mark_task_failed", failed)
    monkeypatch.setattr(
        service.GenerateService, "_cleanup_failed_outputs", lambda **kwargs: None
    )
    service.GenerateService.execute_task(1)
    failed.assert_not_called()
    service.GenerateService._save_aiend_outputs.assert_called_once()


def test_cancelled_execution_after_provider_completion_never_saves_or_settles(monkeypatch):
    task = SimpleNamespace(id=1, user_id=7, task_id='cancelled-after-provider',
                           result_summary={}, provider_task_id=None,
                           model=SimpleNamespace(code='test-image'))
    monkeypatch.setattr(service, 'close_old_connections', lambda: None)
    monkeypatch.setattr(service.connections, 'close_all', lambda: None)
    monkeypatch.setattr(service.GenerationMapper, 'claim_task_for_execution',
                        lambda **kwargs: setattr(task, 'started_at', kwargs['claim_started_at']) or 1)
    monkeypatch.setattr(service.GenerationMapper, 'get_task_by_id', lambda _: task)
    monkeypatch.setattr(service.GenerateService, '_advance_routed_generation', lambda _: {'images': []})
    monkeypatch.setattr(service.transaction, 'atomic', nullcontext)
    monkeypatch.setattr(service.GenerationMapper, 'lock_execution_claim', lambda *args: False)
    save, settle, mark = Mock(), Mock(), Mock()
    monkeypatch.setattr(service.GenerateService, '_save_aiend_outputs', save)
    monkeypatch.setattr(service.GenerateService, '_settle_points', settle)
    monkeypatch.setattr(service.GenerationMapper, 'mark_task_success', mark)
    service.GenerateService.execute_task(1)
    # Staging precedes the final lease check. A stale worker cannot register
    # output or settle, and must remove only its own staged objects.
    save.assert_called_once()
    settle.assert_not_called()
    mark.assert_not_called()
