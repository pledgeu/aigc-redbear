"""Exercise the Common worker with a temporary ledger, frozen time and fake I/O."""
from datetime import timedelta
import json
import socket
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from django.db import OperationalError
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment  # noqa: F401
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_billing_core import (
    task_for, state, GenerateTask, GenerationMapper, GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from applications.hidata_backend.hidata_common_backend.src.controller.generation_controller import generation_router
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema

ORIGINAL_DISPATCH = GenerateService.dispatch_task


@pytest.fixture
def worker(environment, monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", Mock(side_effect=AssertionError("offline test")))
    monkeypatch.setattr(socket.socket, "connect_ex", Mock(side_effect=AssertionError("offline test")))
    monkeypatch.setattr(GenerateService, "dispatch_task", staticmethod(ORIGINAL_DISPATCH))
    for name, value in {
        "CELERY_TASK_TIME_LIMIT": 1860,
        "GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS": 300,
        "GENERATION_TASK_TIMEOUT_SECONDS": 2700,
        "CELERY_DISPATCH_RECOVERY_GRACE_SECONDS": 30,
        "CELERY_DISPATCH_RECOVERY_BATCH_SIZE": 100,
        "CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS": 60,
    }.items():
        monkeypatch.setattr(service.settings, name, value)
    environment.model.provider.code = "wavespeed"
    environment.model.provider.save(update_fields=["code"])
    environment.client.app.include_router(generation_router)
    runner = SimpleNamespace(env=environment, now=timezone.now(), calls=[], publishes=[])
    monkeypatch.setattr(timezone, "now", lambda: runner.now)
    monkeypatch.setattr(service.AssetService, "create_task_assets", lambda *_: None)
    monkeypatch.setattr(GenerateService, "_save_aiend_outputs", lambda **_: {"output_count": 1})
    monkeypatch.setattr(service.PricingService, "calculate_settlement", lambda **_: SimpleNamespace(
        point=6, pricing_snapshot={"settlement_result": {}}))
    monkeypatch.setattr(GenerateService, "_build_aiend_payload", lambda *_: {"prompt": "test"})

    def provider(job):
        runner.calls.append(job["action"])
        return {"state": "submitted" if job["action"] == "submit" else "completed",
                "provider_task_id": "paid-A", "poll_after_seconds": 5, "result": {"images": []}}

    def publish(**kwargs):
        runner.publishes.append(kwargs)
        return f"id-{len(runner.publishes)}"

    monkeypatch.setattr(service.aiend_client, "provider_job", provider)
    monkeypatch.setattr(service.celery_client, "publish_generation_task", publish)
    return runner


def queued_task(worker):
    task = task_for(worker.env)
    GenerateTask.objects.filter(pk=task.pk).update(result_summary={})
    return task


@pytest.mark.parametrize("age", [2700, 2701])
def test_expired_queue_releases_only_unsent_task(worker, age):
    task = queued_task(worker)
    worker.now += timedelta(seconds=age)
    GenerateService.execute_task(task.id)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert (task.status, task.error_code) == ("failed", "PROVIDER_TASK_TIMEOUT")
    assert not worker.calls and not worker.publishes
    assert state(worker.env)[:2] == (50, 0)
    assert [entry["change_amount"] for entry in state(worker.env)[2]] == [-10, 10]


@pytest.mark.parametrize("age,failed_phase", [(0, None), (2696, None), (0, "polling"),
                                               (600, "polling"), (2696, "completed")])
def test_queue_and_checkpoint_repair_do_not_consume_poll_budget(worker, monkeypatch, age, failed_phase):
    task = queued_task(worker)
    worker.now += timedelta(seconds=age)
    save = GenerationMapper.save_provider_job
    failures = []

    def glitch(pk, job, **kwargs):
        if not failures and job.get("phase") == failed_phase:
            failures.append(1)
            raise OperationalError("simulated lost db connection after provider ack")
        return save(pk, job, **kwargs)

    monkeypatch.setattr(GenerationMapper, "save_provider_job", staticmethod(glitch))
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert worker.calls == ["submit"] and task.provider_task_id == "paid-A"
    assert task.status == "pending"
    assert task.result_summary["_provider_job"]["accepted_at"] == worker.now.timestamp()
    assert worker.publishes == [{"task_pk": task.id, "countdown": 5}]
    assert state(worker.env)[:2] == (40, 10)
    GenerateService.execute_task(task.id)
    assert worker.calls == ["submit"]
    worker.now += timedelta(seconds=5)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    if failed_phase == "completed":
        assert task.status == "pending" and state(worker.env)[:2] == (40, 10)
        worker.now += timedelta(seconds=5)
        GenerateService.execute_task(task.id)
        task.refresh_from_db()
    assert bool(failures) == bool(failed_phase)
    assert task.status == "success" and worker.calls == ["submit", "poll"]
    assert state(worker.env)[:2] == (44, 0)
    assert [entry["change_amount"] for entry in state(worker.env)[2]] == [-10, 4]


def test_expired_accepted_job_reconciles_only_its_original_id(worker, monkeypatch):
    task = queued_task(worker)
    GenerateService.execute_task(task.id)
    received = worker.now
    worker.now += timedelta(seconds=2699)
    provider = service.aiend_client.provider_job
    poll = Mock(return_value={"state": "processing", "provider_task_id": "paid-A", "poll_after_seconds": 2})
    monkeypatch.setattr(service.aiend_client, "provider_job", poll)
    GenerateService.execute_task(task.id)
    assert worker.publishes[-1]["countdown"] == 2
    worker.now += timedelta(seconds=2)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.result_summary["_provider_job"]["accepted_at"] == received.timestamp()
    assert task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    assert worker.publishes[-1]["countdown"] == 60 and state(worker.env)[:2] == (40, 10)
    assert worker.env.client.get(f"/api/generation/tasks/{task.task_id}").json()["reconciliation_manual_required"] is False
    assert all(c.args[0]["action"] == "poll" and c.args[0]["provider_task_id"] == "paid-A"
               for c in poll.call_args_list)
    monkeypatch.setattr(service.aiend_client, "provider_job", provider)
    worker.now += timedelta(seconds=60)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "success" and state(worker.env)[:2] == (44, 0)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("age", [5, 2701])
def test_poll_validation_422_preserves_accepted_job(worker, monkeypatch, legacy, age):
    task = queued_task(worker)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    job = task.result_summary["_provider_job"]
    if legacy:
        job.pop("accepted_at")
        task.save(update_fields=["result_summary"])
    worker.now += timedelta(seconds=age)
    # Exercise the actual Common decoder against AIEND's RequestValidationError
    # envelope, which contains no evidence of an upstream task failure.
    response = requests.Response()
    response.status_code = 422
    response._content = json.dumps({
        "success": False, "code": 422, "message": "请求参数校验失败", "data": None,
    }).encode()
    transport = Mock(return_value=response)
    with monkeypatch.context() as scoped:
        scoped.setattr(requests, "post", transport)
        scoped.setattr(service.aiend_client, "provider_job",
                       lambda data: service.aiend_client._post("/internal/provider-jobs", data))
        GenerateService.execute_task(task.id)
        GenerateService.execute_task(task.id)
    assert transport.call_count == 1
    request = transport.call_args.kwargs["json"]
    assert (request["action"], request["provider_task_id"]) == ("poll", "paid-A")
    task.refresh_from_db()
    saved = task.result_summary["_provider_job"]
    assert (task.status, task.provider_task_id, saved["phase"]) == ("pending", "paid-A", "polling")
    assert saved.get("accepted_at") == job.get("accepted_at") and saved["reconciliation_required"]
    assert worker.publishes[-1] == {"task_pk": task.id, "countdown": 60}
    assert state(worker.env)[:2] == (40, 10) and len(state(worker.env)[2]) == 1
    worker.now += timedelta(seconds=60)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "success" and worker.calls == ["submit", "poll"]
    assert state(worker.env)[:2] == (44, 0)


def test_explicit_terminal_rejection_still_releases_reservation(worker, monkeypatch):
    task = queued_task(worker)
    GenerateService.execute_task(task.id)
    worker.now += timedelta(seconds=2701)
    terminal = Mock(side_effect=service.AiendClientError(
        "供应商已拒绝任务", "INPUT_CONTENT_POLICY_VIOLATION", 422,
    ))
    monkeypatch.setattr(service.aiend_client, "provider_job", terminal)
    GenerateService.execute_task(task.id)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert terminal.call_count == 1 and terminal.call_args.args[0]["provider_task_id"] == "paid-A"
    assert task.status == "failed" and state(worker.env)[:2] == (50, 0)
    assert [entry["change_amount"] for entry in state(worker.env)[2]] == [-10, 10]


@pytest.mark.parametrize("initial", ["pending", "processing"])
def test_recovery_rotates_past_an_undrained_head(worker, initial):
    GenerateTask.objects.bulk_create([
        GenerateTask(task_id=f"GT{i}", user=worker.env.user, model=worker.env.model,
                     task_type="text_to_image", status=initial)
        for i in range(250)
    ])
    worker.now += timedelta(hours=1)
    task_ids = set(GenerateTask.objects.values_list("id", flat=True))
    for expected in (100, 200, 250, 250, 250):
        assert GenerateService.recover_dispatch_tasks()["published_count"] == 100
        assert len({s["task_pk"] for s in worker.publishes}) == expected
        worker.now += timedelta(seconds=60)
    assert {s["task_pk"] for s in worker.publishes} == task_ids
    assert len(worker.publishes) == 500
    assert set(GenerateTask.objects.values_list("dispatch_attempts", flat=True)) == {2}


@pytest.mark.parametrize("mode", ["unpublished", "published", "poll_wait", "processing", "manual"])
def test_idempotent_replays_never_publish(worker, mode):
    env = worker.env
    task = queued_task(worker)
    body = dict(model_code=task.model.code, task_type="text_to_image", prompt="synthetic")
    key = "replay-test-01"
    fields = dict(idempotency_key=key,
                  request_hash=GenerateService._build_create_request_hash(GenerateTaskCreateSchema.model_validate(body)))
    if mode != "unpublished":
        fields.update(dispatch_status="published", dispatch_attempts=1, last_dispatch_at=worker.now)
    if mode == "poll_wait":
        fields.update(provider_task_id="paid-A", result_summary={"_provider_job": {
            "provider_task_id": "paid-A", "phase": "polling", "next_poll_at": worker.now.timestamp() + 60}})
    if mode == "processing":
        fields.update(status="processing")
    if mode == "manual":
        fields.update(result_summary={"_provider_job": {"reconciliation_manual_required": True}})
    GenerateTask.objects.filter(pk=task.id).update(**fields)
    headers = {"Idempotency-Key": key, "X-Generation-Quote-Token": "replay-fixture"}
    for _ in range(16):
        response = env.client.post("/api/generation/tasks", headers=headers, json=body)
        assert response.status_code == 202, response.text
        assert response.json()["task_id"] == task.task_id
        assert response.json()["reconciliation_manual_required"] is (mode == "manual")
    assert GenerateTask.objects.count() == 1 and len(state(env)[2]) == 1
    assert not worker.publishes
    worker.now += timedelta(seconds=31)
    assert GenerateService.recover_dispatch_tasks()["published_count"] == int(mode in {"unpublished", "published"})


def test_new_task_is_dispatched_once_and_replays_are_read_only(worker, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import model_access_service
    from applications.hidata_backend.hidata_common_backend.src.utils.generation_quote import create_generation_quote_token

    env = worker.env
    monkeypatch.setattr(model_access_service, "select_initial_execution_model", lambda user, model, test: model)
    monkeypatch.setattr(GenerateService, "_prepare_generation_request",
                        lambda **_: (env.model, {}, [], service.PricingService.calculate_quote()))
    body = dict(model_code=env.model.code, task_type="text_to_image", prompt="synthetic")
    request_hash = GenerateService._build_create_request_hash(GenerateTaskCreateSchema.model_validate(body))
    token, _ = create_generation_quote_token(user_id=env.user.id, request_hash=request_hash, quoted_point=7)
    headers = {"Idempotency-Key": "create-task-1", "X-Generation-Quote-Token": token}
    for _ in range(3):
        response = env.client.post("/api/generation/tasks", headers=headers, json=body)
        assert response.status_code == 202, response.text
    task = GenerateTask.objects.get()
    assert state(env)[:2] == (43, 7) and len(state(env)[2]) == 1
    assert task.dispatch_attempts == 1 and task.dispatch_status == "published"
    assert worker.publishes == [{"task_pk": task.pk}]


def test_broker_failure_has_bounded_recovery_and_fenced_receipts(worker, monkeypatch):
    task = queued_task(worker)
    first = worker.now
    with monkeypatch.context() as scoped:
        scoped.setattr(service.celery_client, "publish_generation_task",
                       Mock(side_effect=service.CeleryClientError("broker unavailable")))
        with pytest.raises(service.BusinessException):
            GenerateService.dispatch_task(task.pk)
    assert GenerateService.dispatch_task(task.pk) is None
    assert GenerateService.recover_dispatch_tasks()["candidate_count"] == 0
    worker.now += timedelta(seconds=31)
    assert GenerateService.recover_dispatch_tasks()["published_count"] == 1
    assert GenerationMapper.mark_dispatch_failure(task.pk, "late", claimed_at=first) == 0
    assert GenerateService.recover_dispatch_tasks()["candidate_count"] == 0
    task.refresh_from_db()
    assert task.dispatch_status == "published" and task.dispatch_attempts == 2
    assert state(worker.env)[:2] == (40, 10)


def test_repaired_ack_broker_failure_falls_back_to_beat(worker, monkeypatch):
    task = queued_task(worker)
    save = GenerationMapper.save_provider_job
    interrupted = []

    def fail_once(pk, job, **kwargs):
        if not interrupted and job.get("provider_task_id"):
            interrupted.append(True)
            raise OperationalError("lost first acknowledgement")
        return save(pk, job, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(GenerationMapper, "save_provider_job", staticmethod(fail_once))
        scoped.setattr(service.celery_client, "publish_generation_task",
                       Mock(side_effect=service.CeleryClientError("broker unavailable")))
        GenerateService.execute_task(task.pk)
    assert interrupted and worker.calls == ["submit"] and not worker.publishes
    assert GenerateService.recover_dispatch_tasks()["candidate_count"] == 0
    worker.now += timedelta(seconds=60)
    assert GenerateService.recover_dispatch_tasks()["published_count"] == 1
    GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.status == "success" and worker.calls == ["submit", "poll"]
    assert state(worker.env)[:2] == (44, 0)
