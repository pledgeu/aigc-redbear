"""Run the actual ORM JSON deadline predicates against an isolated SQLite DB."""
from datetime import timedelta
from types import SimpleNamespace

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from django.db import connections, models
from django.db.backends.base.base import BaseDatabaseWrapper
from django.utils import timezone
from applications.hidata_backend.hidata_common_backend.src.mapper import generation_mapper as mapper

_ensure_connection = BaseDatabaseWrapper.ensure_connection


class PollTask(models.Model):
    status = models.CharField(max_length=32, default="pending")
    dispatch_status = models.CharField(max_length=32, default="pending")
    progress = models.IntegerField(default=5)
    dispatch_attempts = models.IntegerField(default=0)
    result_summary = models.JSONField(default=dict)
    provider_task_id = models.CharField(max_length=255, null=True)
    submitted_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    last_dispatch_at = models.DateTimeField(null=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=100, null=True)
    error_message = models.TextField(null=True)

    class Meta:
        app_label = "poll_schedule_test"


def test_early_duplicate_messages_are_fenced_and_legacy_tasks_remain_claimable(monkeypatch):
    alias = "poll_schedule_test"
    connections.databases[alias] = {
        **connections.databases["default"], "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:", "OPTIONS": {}, "AUTOCOMMIT": True,
    }
    connection = connections[alias]
    # Keep the repository's network/database guard for every other connection.
    # Only this isolated, in-memory SQLite fixture may execute SQL.
    monkeypatch.setattr(connection, "ensure_connection", lambda: _ensure_connection(connection))
    now = timezone.now()
    old = now - timedelta(minutes=5)
    try:
        with connection.schema_editor() as schema:
            schema.create_model(PollTask)
        objects = PollTask.objects.using(alias)
        monkeypatch.setattr(mapper, "GenerateTask", SimpleNamespace(objects=objects))
        legacy = objects.create(submitted_at=old, updated_at=old)
        due = objects.create(submitted_at=old, updated_at=old, result_summary={
            "_provider_job": {"next_poll_at": now.timestamp() - 1, "provider_task_id": "paid-1"}})
        future = objects.create(submitted_at=old, updated_at=old, result_summary={
            "_provider_job": {"next_poll_at": now.timestamp() + 60, "provider_task_id": "paid-2"}})
        assert mapper.GenerationMapper.list_dispatch_recovery_task_ids(old + timedelta(seconds=30), 10) == [legacy.id, due.id]
        # A published recovery message should not crowd out the next oldest
        # task before the broker has had time to deliver the first message.
        objects.filter(id=due.id).update(dispatch_status="published", last_dispatch_at=now, provider_task_id="paid-1")
        stale = objects.create(status="processing", submitted_at=old, updated_at=old, last_dispatch_at=old)
        objects.create(status="processing", submitted_at=old, updated_at=old, last_dispatch_at=now)
        cutoff = now - timedelta(seconds=30)
        assert mapper.GenerationMapper.list_dispatch_recovery_task_ids(cutoff, 10) == [legacy.id]
        assert mapper.GenerationMapper.list_provider_recovery_task_ids(cutoff, 10, retry_before=cutoff) == [stale.id]
        assert mapper.GenerationMapper.claim_task_for_execution(future.id, old, claim_started_at=now) == 0
        for task in (legacy, due):
            assert mapper.GenerationMapper.claim_task_for_execution(task.id, old, claim_started_at=now) == 1
            assert mapper.GenerationMapper.claim_task_for_execution(task.id, old, claim_started_at=now) == 0
        # A later duplicate cannot query the provider again before the next deadline.
        mapper.GenerationMapper.save_provider_job(due.id, {
            "phase": "polling", "provider_task_id": "paid-1", "next_poll_at": now.timestamp() + 5,
        }, defer=True, expected_started_at=now)
        assert mapper.GenerationMapper.claim_task_for_execution(due.id, old, claim_started_at=now) == 0
        assert mapper.GenerationMapper.claim_task_for_execution(due.id, old, claim_started_at=now + timedelta(seconds=6)) == 1
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]
