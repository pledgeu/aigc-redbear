"""Dispatcher races against a real row lock. Run alone with --noconftest."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import timedelta
from pathlib import Path
import runpy
from threading import Barrier, Event
from uuid import uuid4

from django.db import connection, connections, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
import pytest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[4] /
                             "deploy/releases/20261212-hispeed-commercial-runtime/test_admission_postgres.py"))
platform = fixture["platform"]


def pending(platform):
    owner = fixture["caller"](platform)
    return platform.GenerateTask.objects.create(
        user_id=owner.user_id, task_type="text_to_image", prompt="x" * 16384,
        **{platform.tasks.NUMBER_FIELD: "GT" + uuid4().hex})


def test_submit_does_not_wait_for_media_settlement(platform, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as worker

    task = pending(platform)
    held, release = Event(), Event()

    def settle():
        try:
            now = timezone.now()
            assert worker.GenerationMapper.claim_task_for_execution(
                task.pk, now - timedelta(hours=1), claim_started_at=now, celery_task_id="published") == 1
            with transaction.atomic():
                assert worker.GenerationMapper.lock_execution_claim(task.pk, now)
                held.set()
                assert release.wait(5)
                platform.GenerateTask.objects.filter(pk=task.pk).update(status="success")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        def publish(task_pk):
            assert task_pk == task.pk
            futures.append(pool.submit(settle))
            assert held.wait(3)
            return "published"

        futures = []
        monkeypatch.setattr(worker.celery_client, "publish_generation_task", publish)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '300ms'")
            assert worker.GenerateService.dispatch_task(task.pk) == "published"
        finally:
            release.set()
            with connection.cursor() as cursor:
                cursor.execute("RESET lock_timeout")
        futures[0].result(timeout=5)
    task.refresh_from_db()
    assert task.status == "success"
    assert (task.dispatch_status, task.last_celery_task_id, task.dispatch_attempts) == ("published", "published", 1)


def test_claim_keeps_the_producers_receipt(platform):
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
    task = pending(platform)
    assert GenerationMapper.mark_dispatch_success(task, "already-published") == 1
    task.refresh_from_db()
    sent = task.last_dispatch_at
    assert GenerationMapper.claim_task_for_execution(
        task.pk, timezone.now() - timedelta(minutes=5), celery_task_id="older-redelivery") == 1
    task.refresh_from_db()
    assert task.last_celery_task_id == "already-published" and task.last_dispatch_at == sent
    assert task.dispatch_attempts == 1 and task.status == "processing"


def test_late_ack_cannot_overwrite_new_dispatch_or_delayed_poll(platform, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as worker

    task = pending(platform)
    now = timezone.now()

    def poll(task_pk):
        assert worker.GenerationMapper.claim_task_for_execution(
            task_pk, now - timedelta(hours=1), claim_started_at=now) == 1
        worker.GenerationMapper.save_provider_job(
            task_pk, {"provider_task_id": "accepted", "next_poll_at": now.timestamp() + 10},
            defer=True, expected_started_at=now)
        return "late"

    monkeypatch.setattr(worker.celery_client, "publish_generation_task", poll)
    assert worker.GenerateService.dispatch_task(task.pk) == "late"
    task.refresh_from_db()
    assert task.dispatch_status == "pending" and task.provider_task_id == "accepted"
    assert worker.GenerateService.dispatch_task(task.pk) is None

    def raced(task_pk):
        platform.GenerateTask.objects.filter(pk=task_pk).update(
            dispatch_status="published", last_celery_task_id="new", dispatch_attempts=1, last_dispatch_at=now)
        raise worker.CeleryClientError("late failure")

    other = pending(platform)
    monkeypatch.setattr(worker.celery_client, "publish_generation_task", raced)
    with pytest.raises(worker.BusinessException):
        worker.GenerateService.dispatch_task(other.pk)
    other.refresh_from_db()
    assert other.dispatch_status == "published" and other.last_celery_task_id == "new"


def test_dispatch_projects_only_state_and_retries_failures(platform, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as worker

    task = pending(platform)

    def unavailable(task_pk):
        raise worker.CeleryClientError("offline")

    monkeypatch.setattr(worker.celery_client, "publish_generation_task", unavailable)
    with pytest.raises(worker.BusinessException) as failure:
        worker.GenerateService.dispatch_task(task.pk)
    assert failure.value.status_code == 503
    task.refresh_from_db()
    assert task.dispatch_status == "failed" and task.dispatch_attempts == 1
    monkeypatch.setattr(worker.celery_client, "publish_generation_task", lambda task_pk: "retry")
    with CaptureQueriesContext(connection) as trace:
        assert worker.GenerateService.dispatch_task(task.pk) == "retry"
    reads = [entry["sql"] for entry in trace if entry["sql"].startswith("SELECT")]
    assert len(reads) == 1 and " JOIN " not in reads[0] and '"prompt"' not in reads[0]
    task.refresh_from_db()
    assert task.dispatch_status == "published" and task.last_celery_task_id == "retry"
    assert task.dispatch_attempts == 2 and task.dispatch_error is None


def test_overlapping_sweeps_only_publish_once(platform, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as worker

    task = pending(platform)
    now = timezone.now()
    platform.GenerateTask.objects.filter(pk=task.pk).update(submitted_at=now - timedelta(hours=1))
    arrive = Barrier(2)
    entered, release = Event(), Event()
    published = []

    def candidates(**kwargs):
        arrive.wait(timeout=5)
        return [task.pk]

    def publish(task_pk):
        published.append(task_pk)
        entered.set()
        assert release.wait(5)
        return "accepted"

    def sweep():
        try:
            return worker.GenerateService.recover_dispatch_tasks()
        finally:
            connections.close_all()

    monkeypatch.setattr(worker.GenerationMapper, "list_dispatch_recovery_task_ids", candidates)
    monkeypatch.setattr(worker.GenerationMapper, "list_provider_recovery_task_ids", lambda *a, **kw: [])
    monkeypatch.setattr(worker.celery_client, "publish_generation_task", publish)
    with ThreadPoolExecutor(max_workers=2) as pool:
        sweeps = [pool.submit(sweep) for _ in range(2)]
        try:
            assert entered.wait(3)
            # Return the first publisher's confirmation only after the other
            # scanner has either skipped or attempted its own publication.
            wait(sweeps, timeout=1, return_when=FIRST_COMPLETED)
        finally:
            release.set()
        reports = [future.result(timeout=5) for future in sweeps]
    assert published == [task.pk]
    assert sum(report["published_count"] for report in reports) == 1
    assert sum(report["skipped_count"] for report in reports) == 1


@pytest.mark.parametrize("status", ["pending", "processing"])
def test_interrupted_reservation_expires_without_renewing_worker(platform, status):
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper

    task = pending(platform)
    old = timezone.now() - timedelta(days=1)
    platform.GenerateTask.objects.filter(pk=task.pk).update(
        submitted_at=old, updated_at=old, status=status, started_at=old if status == "processing" else None)
    cutoff = timezone.now() - timedelta(seconds=30)

    def candidates(retry_before):
        if status == "pending":
            return GenerationMapper.list_dispatch_recovery_task_ids(retry_before, 100)
        return GenerationMapper.list_provider_recovery_task_ids(old, 100, retry_before=retry_before)

    assert task.pk in candidates(cutoff)
    state = GenerationMapper.get_dispatch_state(task.pk)
    assert GenerationMapper.reserve_recovery(state, cutoff)
    task.refresh_from_db()
    assert task.updated_at == old and task.status == status
    assert task.pk not in candidates(cutoff)
    assert task.pk in candidates(task.last_dispatch_at)
    # A newer reservation must also fence the old broker's success.
    latest = GenerationMapper.get_dispatch_state(task.pk)
    assert GenerationMapper.reserve_recovery(latest, task.last_dispatch_at)
    assert GenerationMapper.mark_dispatch_success(state, "old") == 0
    assert GenerationMapper.mark_dispatch_success(latest, "latest") == 1
