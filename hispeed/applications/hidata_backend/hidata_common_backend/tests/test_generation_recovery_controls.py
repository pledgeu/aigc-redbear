"""Claim renewal, local delivery failures, and orderly shutdown without live services."""
from datetime import timedelta
import json
import signal
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment  # noqa: F401
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import (
    _accepted_audio, chain, tick,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.service import generation_heartbeat as heartbeat
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from scripts import hispeed
from scripts.review_generation_failure import read_review


def test_hispeed_local_delivery_backoff_is_bounded_and_query_is_read_only(chain, monkeypatch):  # noqa: F811
    env, _, requests, _, _ = chain
    task = _accepted_audio(chain)
    service.GenerateService.execute_task(task.pk)
    upload = Mock(side_effect=OSError("private-cloud-path"))
    monkeypatch.setattr(service.oss_util, "upload_url", upload)
    for failures, delay in enumerate((60, 120, 240, 480, *[900] * 7, None), 1):
        before = timezone.now().timestamp()
        tick(task)
        job = task.result_summary["_provider_job"]
        if failures == 1:
            count = len(requests)
            receipt = job["result"]
            original = job["provider_task_id"]
        assert job["result"] == receipt and job["provider_task_id"] == original
        assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
        assert job["delivery_failures"] == failures
        assert job["reconciliation_manual_required"] is (delay is None)
        if delay:
            assert before <= job["next_poll_at"] - delay <= timezone.now().timestamp()
        else:
            assert "next_poll_at" not in job
        assert service.GenerateService.dispatch_task(task.pk) is None
        service.GenerateService.execute_task(task.pk)
        assert upload.call_count == failures and len(requests) == count
    assert not service.GenerationMapper.list_dispatch_recovery_task_ids(timezone.now() + timedelta(days=7), 10)
    assert not GenerateTaskOutput.objects.exists()
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == task.quoted_point > 0
    assert PointTransaction.objects.count() == 1
    with CaptureQueriesContext(connection) as queries:
        review = read_review(task.pk)
    assert len(queries) == 1 and queries[0]["sql"].startswith("SELECT")
    assert review["manual_review"] and not review["retry_scheduled"] and review["delivery_failures"] == 12
    assert original not in str(review) and "private-cloud-path" not in str(review) and "https:" not in str(review)


@pytest.mark.parametrize("counter", [-1, 12, True, "3"])
def test_corrupt_or_already_exhausted_blob_counters_are_isolated(chain, monkeypatch, counter):  # noqa: F811
    _, _, requests, _, _ = chain
    task = _accepted_audio(chain)
    job = task.result_summary["_provider_job"]
    job.update(phase="completed", result={"images": []}, delivery_failures=counter)
    task.save(update_fields=["result_summary"])
    before = len(requests)
    save = Mock()
    monkeypatch.setattr(service.GenerateService, "_save_aiend_outputs", save)
    tick(task)
    save.assert_not_called()
    assert len(requests) == before and read_review(task.pk)["manual_review"]


def test_worker_death_cannot_bypass_paid_delivery_budget(chain, monkeypatch):  # noqa: F811
    class WorkerLost(BaseException):
        pass

    env, _, requests, _, _ = chain
    task = _accepted_audio(chain)
    service.GenerateService.execute_task(task.pk)
    upload = Mock(side_effect=WorkerLost())
    monkeypatch.setattr(service.oss_util, "upload_url", upload)
    for index in range(service.GenerateService.DELIVERY_FAILURE_LIMIT):
        with pytest.raises(WorkerLost):
            tick(task)
        if index == 0:
            count = len(requests)
        GenerateTask.objects.filter(pk=task.pk).update(updated_at=timezone.now() - timedelta(days=1))
    tick(task)
    assert upload.call_count == 12 and len(requests) == count
    assert read_review(task.pk)["delivery_failures"] == 12 and read_review(task.pk)["manual_review"]
    env.wallet.refresh_from_db()
    assert task.status == "pending" and env.wallet.frozen_balance == task.quoted_point
    assert not GenerateTaskOutput.objects.exists() and PointTransaction.objects.count() == 1


def test_heartbeat_only_renews_current_claim_and_never_reuses_replaced_epoch(chain):  # noqa: F811
    task = _accepted_audio(chain)
    now = timezone.now()
    old = now - timedelta(days=1)
    GenerateTask.objects.filter(pk=task.id).update(status="processing", started_at=old, updated_at=old)
    assert heartbeat.renew_claim(task.pk, old)
    task.refresh_from_db()
    assert task.updated_at >= now and task.started_at == old
    assert service.GenerationMapper.claim_task_for_execution(task.id, now - timedelta(seconds=5)) == 0
    GenerateTask.objects.filter(pk=task.pk).update(started_at=now, updated_at=old)
    assert not heartbeat.renew_claim(task.pk, old)
    task.refresh_from_db()
    assert task.updated_at == old
    GenerateTask.objects.filter(pk=task.pk).update(status="success")
    assert not heartbeat.renew_claim(task.pk, now)


def test_unconfirmed_paid_poll_eventually_requires_manual_review(environment, monkeypatch):  # noqa: F811
    from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_billing_core import prepare_accepted_task

    task = prepare_accepted_task(environment, monkeypatch, elapsed=2 * 86400)
    job = task.result_summary["_provider_job"]
    job.update(reconciliation_required=True, next_poll_at=0,
               reconciliation_started_at=(timezone.now() - timedelta(hours=25)).isoformat())
    task.save(update_fields=["result_summary"])
    provider = Mock()
    monkeypatch.setattr(service.aiend_client, "provider_job", provider)
    service.GenerateService.execute_task(task.pk)
    service.GenerateService.execute_task(task.pk)
    provider.assert_not_called()
    task.refresh_from_db()
    assert read_review(task.pk)["manual_review"] and task.provider_task_id == "original-paid-id"
    assert "next_poll_at" not in task.result_summary["_provider_job"]
    environment.wallet.refresh_from_db()
    assert environment.wallet.frozen_balance == task.quoted_point
    assert PointTransaction.objects.count() == 1


@pytest.mark.parametrize("limit", [0, 10])
def test_heartbeat_stops_when_time_budget_or_ownership_ends(limit, monkeypatch):
    pulse = Event()
    renew = Mock(side_effect=lambda *_: pulse.set() or False)
    monkeypatch.setattr(heartbeat, "renew_claim", renew)
    now = timezone.now()
    with heartbeat.execution_heartbeat(1, now, time_limit=limit, interval=0.001):
        assert pulse.wait(timeout=1 if limit else 0.03) is bool(limit)
    assert renew.call_count == bool(limit)


def test_shutdown_waits_for_worker_without_terminating_dependencies(tmp_path, monkeypatch):
    registry = tmp_path / "processes.json"
    monkeypatch.setattr(hispeed, "REGISTRY", registry)
    hispeed.save({"processes": [
        {"pid": i, "name": name, "marker": name, "started": "epoch"}
        for i, name in enumerate(("redis", "aiend", "worker", "backend"), 1)
    ]})
    markers = {str(entry["pid"]): entry["marker"] for entry in json.loads(registry.read_text())["processes"]}
    calls = []

    def read_status(args, **_):
        return "epoch" if "lstart=" in args else markers[args[2]]

    def status(args, **_):
        return SimpleNamespace(returncode=int(not (busy and args[2] == "3")), stdout="S")

    busy = True
    monkeypatch.setattr(hispeed.subprocess, "check_output", read_status)
    monkeypatch.setattr(hispeed.subprocess, "run", status)
    monkeypatch.setattr(hispeed.time, "sleep", lambda *_: None)
    monkeypatch.setattr(hispeed.os, "killpg", lambda pid, sig: calls.append(("group", pid, sig)))
    monkeypatch.setattr(hispeed.os, "kill", lambda pid, sig: calls.append(("parent", pid, sig)))
    with pytest.raises(RuntimeError, match="registry retained"):
        hispeed.stop()
    assert calls == [("group", 4, signal.SIGTERM), ("parent", 3, signal.SIGTERM)]
    assert registry.exists()
    busy = False
    hispeed.stop()
    assert calls[2:] == [("group", 2, signal.SIGTERM), ("group", 1, signal.SIGTERM)]
    assert not registry.exists()
