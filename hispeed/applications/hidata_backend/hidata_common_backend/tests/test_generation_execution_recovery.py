# ruff: noqa: E402
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment  # noqa: F401

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    generation_service as service,
)
from applications.hidata_backend.hidata_common_backend.src.utils.provider_execution import ProviderExecutionLost

# The offline HTTP fixture stubs dispatch. Exercise the real dispatch path
# below, replacing only the transport to the broker.
_dispatch_task = service.GenerateService.dispatch_task


def test_stale_synchronous_checkpoint_is_dispatched_without_provider_id(monkeypatch):
    task = SimpleNamespace(
        id=9,
        status="processing",
        manual_review=False,
        next_poll_at=None,
        provider_task_id=None,
        updated_at=timezone.now() - timedelta(days=1),
        result_summary={
            "_provider_job": {"phase": "completed", "result": {"text": "saved"}}
        },
    )
    monkeypatch.setattr(GenerationMapper, "get_dispatch_state", lambda _: task)
    published = Mock(return_value="celery-recovery")
    monkeypatch.setattr(service.celery_client, "publish_generation_task", published)
    monkeypatch.setattr(GenerationMapper, "mark_dispatch_success", lambda **_: 1)
    assert service.GenerateService.dispatch_task(9) == "celery-recovery"
    published.assert_called_once_with(task_pk=9)


def test_checkpoint_requires_same_execution_claim(monkeypatch):
    query = Mock()
    query.update.return_value = 0
    manager = Mock()
    manager.filter.return_value = query
    monkeypatch.setattr(service.GenerateTask, "objects", manager)
    started_at = timezone.now()
    import pytest

    with pytest.raises(ProviderExecutionLost, match="执行权"):
        GenerationMapper.save_provider_job(
            9, {"phase": "completed"}, expected_started_at=started_at
        )
    assert manager.filter.call_args.kwargs["started_at"] == started_at
    assert query.update.call_args.kwargs["provider_task_id"] is None


def test_recovery_scans_published_pending_and_all_stale_processing(monkeypatch):
    from django.db.models import QuerySet

    captured = []

    def capture(query):
        captured.append(str(query.query))
        query._result_cache = []  # list() also asks QuerySet.__len__ for its size hint.
        return iter([])

    monkeypatch.setattr(QuerySet, "__iter__", capture)
    assert GenerationMapper.list_dispatch_recovery_task_ids(timezone.now(), 10) == []
    assert "published" in captured[-1]
    assert GenerationMapper.list_provider_recovery_task_ids(timezone.now(), 10) == []
    assert "processing" in captured[-1]
    assert "provider_task_id" not in captured[-1]


def test_stale_worker_cannot_refund_new_claim(monkeypatch):
    from contextlib import nullcontext

    task = SimpleNamespace(id=9, task_id="task-9", started_at=timezone.now())
    monkeypatch.setattr(service.transaction, "atomic", nullcontext)
    monkeypatch.setattr(GenerationMapper, "lock_execution_claim", lambda *a: False)
    failed = Mock()
    refund = Mock()
    monkeypatch.setattr(GenerationMapper, "mark_task_failed", failed)
    monkeypatch.setattr(service.GenerateService, "_refund_points", refund)
    service.GenerateService._mark_task_failed(task, "STALE", "old execution failed")
    failed.assert_not_called()
    refund.assert_not_called()


def test_terminal_submission_failure_refunds_once_under_execution_lock(monkeypatch):
    from contextlib import nullcontext

    task = SimpleNamespace(id=9, task_id="task-9", started_at=timezone.now(), status="processing")
    monkeypatch.setattr(service.transaction, "atomic", nullcontext)
    monkeypatch.setattr(GenerationMapper, "lock_execution_claim", lambda *a: task.status == "processing")
    def mark_failed(**kwargs):
        task.status = "failed"
        return 1
    failed = Mock(side_effect=mark_failed)
    refund = Mock()
    monkeypatch.setattr(GenerationMapper, "mark_task_failed", failed)
    monkeypatch.setattr(service.GenerateService, "_refund_points", refund)
    for _ in range(2):
        service.GenerateService._mark_task_failed(task, "PROVIDER_SUBMISSION_UNKNOWN", "无法确认是否受理")
    assert task.status == "failed"
    failed.assert_called_once()
    refund.assert_called_once()


def test_remix_input_is_signed_only_after_owned_file_resolution(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
        ShowcaseStorage,
    )

    sign = Mock(return_value="https://signed.invalid/owned-remix")
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", sign)
    request = SimpleNamespace(ark_portrait_asset_id=None, role="reference_image")
    file = SimpleNamespace(
        id=5,
        file_type="image",
        mime_type="image/png",
        file_ext="png",
        file_size=20,
        metadata={"source": "showcase_remix"},
        storage_path="showcase/remix/owned.png",
        public_url=None,
    )
    snapshots = service.GenerateService._build_input_file_snapshots([(request, file)])
    assert snapshots[0]["public_url"] == "https://signed.invalid/owned-remix"
    sign.assert_called_once_with("showcase/remix/owned.png")
    file.metadata = {}
    file.public_url = "https://legacy.invalid/a.png"
    assert (
        service.GenerateService._build_input_file_snapshots([(request, file)])[0][
            "public_url"
        ]
        == file.public_url
    )
    assert sign.call_count == 1


def test_delayed_remix_refresh_rechecks_owner_and_keeps_frozen_snapshot(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
        ShowcaseStorage,
    )

    original = {"id": 5, "private_showcase_remix": True, "public_url": "expired"}
    task = SimpleNamespace(user_id=42, input_files=[original])
    owned = SimpleNamespace(
        metadata={"source": "showcase_remix"}, storage_path="owned/42.png"
    )
    lookup = Mock(return_value=owned)
    monkeypatch.setattr(service.FileMapper, "get_user_file_by_id", lookup)
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", lambda _: "fresh-signed")
    monkeypatch.setattr(
        service,
        "build_generation_provider_payload",
        lambda resolved: {"url": resolved.input_files[0]["public_url"]},
    )
    assert service.GenerateService._build_aiend_payload(task) == {"url": "fresh-signed"}
    assert original["public_url"] == "expired"
    lookup.assert_called_once_with(42, 5)
    lookup.return_value = None
    import pytest

    with pytest.raises(service.BusinessException):
        service.GenerateService._build_aiend_payload(task)


def test_new_claim_during_claim_read_pause_does_not_call_provider(monkeypatch):
    task = SimpleNamespace(started_at=timezone.now() - timedelta(hours=1))
    monkeypatch.setattr(service, "close_old_connections", lambda: None)
    monkeypatch.setattr(service.connections, "close_all", lambda: None)
    monkeypatch.setattr(GenerationMapper, "claim_task_for_execution", lambda **kw: 1)
    monkeypatch.setattr(GenerationMapper, "get_task_by_id", lambda pk: task)
    build = Mock()
    monkeypatch.setattr(service.GenerateService, "_build_aiend_payload", build)
    service.GenerateService.execute_task(9)
    build.assert_not_called()


def test_stale_cleanup_cannot_delete_another_execution_outputs(monkeypatch):
    from contextlib import nullcontext

    task = SimpleNamespace(id=9, user_id=42, started_at=timezone.now())
    monkeypatch.setattr(service.transaction, "atomic", nullcontext)
    monkeypatch.setattr(GenerationMapper, "lock_execution_claim", lambda *a: False)
    delete = Mock()
    monkeypatch.setattr(GenerationMapper, "delete_task_outputs", delete)
    service.GenerateService._cleanup_failed_outputs(task, [])
    delete.assert_not_called()


def test_configured_execution_grace_is_shared_by_recovery_and_dispatch(monkeypatch):
    now = timezone.now()
    monkeypatch.setattr(service.timezone, 'now', lambda: now)
    monkeypatch.setattr(service.settings, 'CELERY_TASK_TIME_LIMIT', '1860')
    monkeypatch.setattr(service.settings, 'GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS', 600)
    monkeypatch.setattr(service.settings, 'CELERY_DISPATCH_RECOVERY_GRACE_SECONDS', '30')
    monkeypatch.setattr(service.settings, 'CELERY_DISPATCH_RECOVERY_BATCH_SIZE', '10')
    pending = Mock(return_value=[9])
    processing = Mock(return_value=[])
    monkeypatch.setattr(GenerationMapper, 'list_dispatch_recovery_task_ids', pending)
    monkeypatch.setattr(GenerationMapper, 'list_provider_recovery_task_ids', processing)
    monkeypatch.setattr(service.GenerateService, 'dispatch_task', Mock(return_value='recovered'))
    assert service.GenerateService.recover_dispatch_tasks()['published_count'] == 1
    assert pending.call_args.kwargs['retry_before'] == now - timedelta(seconds=30)
    assert processing.call_args.args[0] == now - timedelta(seconds=2460)


def test_full_recovery_queue_does_not_starve_expired_worker_claims(monkeypatch):
    monkeypatch.setattr(service.settings, 'CELERY_DISPATCH_RECOVERY_BATCH_SIZE', '4')
    monkeypatch.setattr(service.settings, 'CELERY_DISPATCH_RECOVERY_GRACE_SECONDS', '30')
    monkeypatch.setattr(GenerationMapper, 'list_dispatch_recovery_task_ids', Mock(return_value=[1, 2, 3, 4]))
    monkeypatch.setattr(GenerationMapper, 'list_provider_recovery_task_ids', Mock(return_value=[5, 6, 7, 8]))
    dispatch = Mock(return_value='recovered')
    monkeypatch.setattr(service.GenerateService, 'dispatch_task', dispatch)
    assert service.GenerateService.recover_dispatch_tasks()['published_count'] == 4
    assert {call.kwargs['task_pk'] for call in dispatch.call_args_list} == {1, 2, 5, 6}


@pytest.mark.parametrize("statuses,batch", [(("pending",), 2), (("processing",), 2), (("pending", "processing"), 1)])
def test_backlog_recovery_rotates_even_when_grace_is_shorter_than_scan_interval(environment, monkeypatch, statuses, batch):
    monkeypatch.setattr(service.GenerateService, "dispatch_task", staticmethod(_dispatch_task))
    clock = timezone.now()
    tasks = service.GenerateTask.objects.bulk_create([
        service.GenerateTask(task_id=f"GTROTATE{i}", user=environment.user, task_type="text_to_image",
                             status=statuses[i % len(statuses)])
        for i in range(6)
    ])
    published = []

    def publish(task_pk):
        published.append(task_pk)
        return str(task_pk)

    clock += timedelta(days=1)
    monkeypatch.setattr(service.timezone, "now", lambda: clock)
    monkeypatch.setattr(service.settings, "CELERY_DISPATCH_RECOVERY_GRACE_SECONDS", "30")
    monkeypatch.setattr(service.settings, "CELERY_DISPATCH_RECOVERY_BATCH_SIZE", str(batch))
    monkeypatch.setattr(service.celery_client, "publish_generation_task", publish)
    for _ in range(6 // batch):
        assert service.GenerateService.recover_dispatch_tasks()["published_count"] == batch
        clock += timedelta(seconds=60)
    assert sorted(published) == [task.id for task in tasks]


def test_existing_environments_keep_the_original_execution_grace(monkeypatch):
    now = timezone.now()
    monkeypatch.setattr(service.timezone, 'now', lambda: now)
    monkeypatch.setattr(service.settings, 'CELERY_TASK_TIME_LIMIT', '1860')
    monkeypatch.setattr(service.settings, 'GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS', None)
    assert service.GenerateService._execution_stale_before() == now - timedelta(seconds=2160)


def test_cancelled_or_replaced_claim_cannot_be_marked_success(monkeypatch):
    manager = Mock()
    manager.filter.return_value.update.return_value = 0
    monkeypatch.setattr(service.GenerateTask, 'objects', manager)
    started_at = timezone.now()
    assert GenerationMapper.mark_task_success(9, {}, 10, {}, expected_started_at=started_at) == 0
    assert manager.filter.call_args.kwargs == {'id': 9, 'status': 'processing', 'started_at': started_at}
