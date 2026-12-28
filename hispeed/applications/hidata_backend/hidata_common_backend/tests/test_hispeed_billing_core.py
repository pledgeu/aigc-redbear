"""Real disposable-database regressions for the HiSpeed reservation lifecycle.

These test persisted balances and ledger rows; PostgreSQL lock contention is
verified separately because SQLite does not implement SELECT FOR UPDATE.
"""
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment
from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import BillingMapper
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def task_for(env, *, freeze=True, quote=10):
    task = GenerateTask.objects.create(
        task_id=f"GT{uuid4().hex}", user=env.user, model=env.model,
        task_type="text_to_image", status="pending", quoted_point=quote,
        pricing_snapshot={"policy": {"settlement_overage_policy": "cap_at_quote"}},
        result_summary={"_provider_job": {"route": {"open_published_route": True}}},
    )
    if freeze:
        with transaction.atomic():
            GenerateService._freeze_points(task)
    return task


def state(env):
    env.wallet.refresh_from_db()
    return (env.wallet.balance, env.wallet.frozen_balance,
            list(PointTransaction.objects.order_by("id").values(
                "related_id", "transaction_type", "change_amount", "balance_after", "metadata")))


def test_repeated_freeze_and_settlement_preserve_other_tasks_reservation(environment):
    env = environment
    task = task_for(env)
    other = task_for(env)
    with transaction.atomic():
        GenerateService._freeze_points(task)
        assert GenerateService._settle_points(task, 10) == 10
    settled = state(env)
    assert settled[:2] == (30, 10)
    # Even with enough other frozen money, a replay may not debit it again.
    with transaction.atomic():
        assert GenerateService._settle_points(task, 7) == 10
    assert state(env) == settled
    with transaction.atomic():
        GenerateService._refund_points(other, "other refund")
    assert state(env)[:2] == (40, 0)
    assert PointTransaction.objects.filter(related_id=task.id).count() == 1


def test_partial_settlement_is_idempotent_and_never_refundable_again(environment):
    env = environment
    task = task_for(env)
    task_for(env)
    with transaction.atomic():
        assert GenerateService._settle_points(task, 6) == 6
    settled = state(env)
    assert settled[:2] == (34, 10)
    with transaction.atomic():
        assert GenerateService._settle_points(task, 9) == 6
    for transition in (lambda: GenerateService._refund_points(task, "invalid refund"),
                       lambda: GenerateService._freeze_points(task)):
        with pytest.raises(RuntimeError), transaction.atomic():
            transition()
        assert state(env) == settled
    adjustments = PointTransaction.objects.filter(related_id=task.id, transaction_type="task_adjustment")
    assert adjustments.count() == 1 and adjustments.get().change_amount == 4


def test_refund_is_idempotent_and_cannot_be_settled_or_refrozen(environment):
    env = environment
    task = task_for(env)
    task_for(env)
    with transaction.atomic():
        GenerateService._refund_points(task, "failure")
    refunded = state(env)
    assert refunded[:2] == (40, 10)
    with transaction.atomic():
        GenerateService._refund_points(task, "replay")
    assert state(env) == refunded
    for transition in (lambda: GenerateService._settle_points(task, 10),
                       lambda: GenerateService._freeze_points(task)):
        with pytest.raises(RuntimeError), transaction.atomic():
            transition()
        assert state(env) == refunded


@pytest.mark.parametrize("action", ["settle", "refund"])
@pytest.mark.parametrize("damage", ["missing", "amount", "quote", "status", "metadata"])
def test_broken_task_reservation_cannot_spend_other_tasks_frozen_points(environment, action, damage):
    env = environment
    task = task_for(env)
    task_for(env)
    cost = PointTransaction.objects.get(related_id=task.id, transaction_type="task_cost")
    if damage == "missing":
        cost.delete()
    else:
        if damage == "amount":
            cost.change_amount = -9
        elif damage == "quote":
            cost.metadata["quoted_point"] = 9
        elif damage == "status":
            cost.metadata["status"] = "unexpected"
        else:
            cost.metadata = ["malformed"]
        cost.save()
    before = state(env)
    with pytest.raises(RuntimeError), transaction.atomic():
        if action == "settle":
            GenerateService._settle_points(task, 10)
        else:
            GenerateService._refund_points(task, "failure")
    assert state(env) == before


@pytest.mark.parametrize("amount", [-1, True, False, 1.5, Decimal("1.5"), "10", None])
@pytest.mark.parametrize("operation", ["freeze", "refund", "settle", "settle_quote"])
def test_non_integer_or_negative_points_never_reach_the_ledger(environment, amount, operation):
    env = environment
    task = task_for(env)
    before = state(env)
    if operation != "settle":
        task.quoted_point = amount
    with pytest.raises(RuntimeError), transaction.atomic():
        if operation == "freeze":
            GenerateService._freeze_points(task)
        elif operation == "refund":
            GenerateService._refund_points(task, "failure")
        else:
            GenerateService._settle_points(task, amount if operation == "settle" else 10)
    assert state(env) == before


@pytest.mark.parametrize("operation", ["freeze", "refund", "settle"])
def test_ledger_write_failure_rolls_back_balance_and_reservation(environment, monkeypatch, operation):
    env = environment
    task = task_for(env, freeze=operation != "freeze")
    before = state(env)
    def fail(_entry):
        raise RuntimeError("simulated ledger failure")
    monkeypatch.setattr(BillingMapper, "create_point_transaction", fail)
    with pytest.raises(RuntimeError, match="simulated ledger failure"), transaction.atomic():
        if operation == "freeze":
            GenerateService._freeze_points(task)
        elif operation == "refund":
            GenerateService._refund_points(task, "failure")
        else:
            GenerateService._settle_points(task, 6)
    assert state(env) == before


@pytest.mark.parametrize("job", [
    {"phase": "submitting"}, {"phase": "unknown"}, {"phase": "polling"},
    {"phase": "completed"}, {"phase": "rejected"}, {"phase": "unexpected"},
    {"provider_task_id": "accepted"}, {"result": {}}, {"result": None},
])
def test_supplier_submission_checkpoints_cannot_be_cancelled_for_refund(environment, job):
    env = environment
    task = task_for(env)
    task.result_summary = {"_provider_job": job}
    task.save(update_fields=["result_summary"])
    before = state(env)
    with pytest.raises(BusinessException) as exc:
        GenerateService.cancel_task(env.user.id, task.task_id)
    assert exc.value.status_code == 409
    task.refresh_from_db()
    assert task.status == "pending"
    assert state(env) == before


def test_cancel_rechecks_locked_task_after_a_supplier_acceptance_race(environment, monkeypatch):
    env = environment
    task = task_for(env)
    before = state(env)
    original = GenerationMapper.get_user_task_by_task_id
    def read_then_accept(*args, **kwargs):
        stale = original(*args, **kwargs)
        GenerateTask.objects.filter(pk=task.id).update(
            provider_task_id="paid-upstream-job", result_summary={"_provider_job": {"phase": "polling"}})
        return stale
    monkeypatch.setattr(GenerationMapper, "get_user_task_by_task_id", read_then_accept)
    with pytest.raises(BusinessException) as exc:
        GenerateService.cancel_task(env.user.id, task.task_id)
    assert exc.value.status_code == 409
    assert state(env) == before
    task.refresh_from_db()
    assert task.status == "pending" and task.provider_task_id == "paid-upstream-job"


@pytest.mark.parametrize("job", [{}, {"phase": "ready"}])
def test_never_submitted_tasks_still_cancel_and_refund_once(environment, job):
    env = environment
    task = task_for(env)
    task.result_summary = {"_provider_job": job}
    task.save(update_fields=["result_summary"])
    response = GenerateService.cancel_task(env.user.id, task.task_id)
    assert response.status == "cancelled" and state(env)[:2] == (50, 0)
    final = state(env)
    with pytest.raises(BusinessException):
        GenerateService.cancel_task(env.user.id, task.task_id)
    assert state(env) == final
    assert GenerationMapper.claim_task_for_execution(task.id, timezone.now()) == 0


def test_refund_failure_rolls_back_task_cancellation(environment, monkeypatch):
    env = environment
    task = task_for(env)
    before = state(env)
    def fail(*_args, **_kwargs):
        raise RuntimeError("simulated refund failure")
    monkeypatch.setattr(GenerateService, "_refund_points", fail)
    with pytest.raises(RuntimeError, match="simulated refund failure"):
        GenerateService.cancel_task(env.user.id, task.task_id)
    task.refresh_from_db()
    assert task.status == "pending" and state(env) == before


def prepare_accepted_task(env, monkeypatch, *, elapsed=7200):
    from datetime import timedelta
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    task = task_for(env)
    task.model.provider.code = "wavespeed"
    task.model.provider.save(update_fields=["code"])
    GenerateTask.objects.filter(pk=task.id).update(
        submitted_at=timezone.now()-timedelta(seconds=elapsed),
        provider_task_id="original-paid-id",
        result_summary={"_provider_job": {
            "phase": "polling", "provider_task_id": "original-paid-id",
            "route": {"model_code": task.model.code, "provider_code": "wavespeed",
                      "open_published_route": True, "attempted_providers": ["wavespeed"]},
        }},
    )
    monkeypatch.setattr(service.settings, "GENERATION_TASK_TIMEOUT_SECONDS", 120)
    # Only output storage is stubbed; execution claims, ledger, account and final
    # task transitions below all execute against the disposable database.
    monkeypatch.setattr(GenerateService, "_save_aiend_outputs", lambda **_: {"output_count": 1})
    monkeypatch.setattr(service.AssetService, "create_task_assets", lambda *_: None)
    task.refresh_from_db()
    return task


def make_poll_due(task):
    task.refresh_from_db()
    task.result_summary["_provider_job"]["next_poll_at"] = 0
    task.save(update_fields=["result_summary"])


@pytest.mark.parametrize("outcome", ["success", "failed"])
def test_hispeed_timeout_retains_reservation_until_original_job_is_final(environment, monkeypatch, outcome):
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    env = environment
    task = prepare_accepted_task(env, monkeypatch)
    calls, scheduled = [], []
    mode = ["processing"]
    def provider_call(job):
        calls.append(job)
        assert job["action"] == "poll" and job["provider_task_id"] == "original-paid-id"
        if mode[0] == "failed":
            raise service.AiendClientError("confirmed failed", "PROVIDER_FAILED", 422,
                                           terminal_task_id=job["provider_task_id"])
        return {"state": mode[0], "provider_task_id": "original-paid-id", "result": {"images": []}}
    monkeypatch.setattr(service.aiend_client, "provider_job", provider_call)
    monkeypatch.setattr(service.celery_client, "publish_generation_task", lambda **kw: scheduled.append(kw))
    monkeypatch.setattr(service.PricingService, "calculate_settlement", lambda **_: SimpleNamespace(
        point=6, pricing_snapshot={"settlement_result": {}}))
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    assert task.result_summary["_provider_job"]["reconciliation_required"] is True
    assert scheduled == [{"task_pk": task.id, "countdown": 60}]
    assert state(env)[:2] == (40, 10)
    assert PointTransaction.objects.filter(transaction_type="task_refund").count() == 0
    # Duplicate queued messages must respect the lower-frequency poll deadline.
    GenerateService.execute_task(task.id)
    assert len(calls) == 1
    mode[0] = "completed" if outcome == "success" else "failed"
    make_poll_due(task)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert len(calls) == 2 and task.status == outcome
    assert not task.result_summary.get("_provider_job", {}).get("reconciliation_required")
    assert state(env)[:2] == ((44, 0) if outcome == "success" else (50, 0))
    final = state(env)
    GenerateService.execute_task(task.id)
    assert state(env) == final and len(calls) == 2


@pytest.mark.parametrize("phase", ["polling", "submitting", "completed"])
def test_local_failures_before_timeout_never_refund_potentially_paid_hispeed_work(environment, monkeypatch, phase):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    env = environment
    task = prepare_accepted_task(env, monkeypatch, elapsed=10)
    job = task.result_summary["_provider_job"]
    job["phase"] = phase
    if phase == "submitting":
        task.provider_task_id = None
        job.pop("provider_task_id")
    elif phase == "completed":
        job["result"] = {"_stored_provider_result": "private-checkpoint"}
    task.save(update_fields=["result_summary", "provider_task_id"])
    before = state(env)
    def broken(_task):
        raise RuntimeError("local connection/checkpoint restore unavailable")
    monkeypatch.setattr(GenerateService, "_advance_routed_generation", broken)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    assert state(env) == before
    saved = task.result_summary["_provider_job"]
    assert saved["reconciliation_required"] is True
    assert saved["reconciliation_manual_required"] is (phase == "submitting")
    if phase == "completed":
        assert saved["result"] == {"_stored_provider_result": "private-checkpoint"}


def test_unknown_hispeed_submission_requires_manual_reconciliation_and_never_requeues(environment, monkeypatch):
    from datetime import timedelta
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    env = environment
    task = prepare_accepted_task(env, monkeypatch, elapsed=10)
    task.provider_task_id = None
    task.result_summary["_provider_job"] = {"route": task.result_summary["_provider_job"]["route"]}
    task.save(update_fields=["provider_task_id", "result_summary"])
    before = state(env)
    calls = []
    def lost_response(job):
        calls.append(job)
        raise service.AiendClientError("response lost after submission", "UPSTREAM_TIMEOUT", 502)
    monkeypatch.setattr(service.aiend_client, "provider_job", lost_response)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    assert task.result_summary["_provider_job"]["reconciliation_manual_required"] is True
    assert state(env) == before
    assert len(calls) == 1 and calls[0]["action"] == "submit"
    GenerateService.execute_task(task.id)
    assert len(calls) == 1 and state(env) == before
    future = timezone.now() + timedelta(days=10)
    assert task.id not in GenerationMapper.list_dispatch_recovery_task_ids(future, 100)
    assert task.id not in GenerationMapper.list_provider_recovery_task_ids(future, 100)
    assert GenerationMapper.claim_task_for_execution(task.id, future, claim_started_at=future) == 0
    # Exercise the original dispatch implementation (environment stubs it for API setup).
    assert task.result_summary["_provider_job"]["phase"] == "unknown"
    with pytest.raises(BusinessException):
        GenerateService.cancel_task(env.user.id, task.task_id)
    assert state(env) == before


def test_legacy_published_image_connection_without_route_flag_retains_unknown_charge(environment, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    from applications.hidata_backend.hidata_common_backend.src.service import open_image_connection_service as images
    env = environment
    task = task_for(env)
    task.result_summary = {"_provider_job": {"route": {
        "provider_code": "openai_images_v1", "model_code": env.model.code,
        "open_image_connection_id": str(env.connection.id),
    }}}
    task.save(update_fields=["result_summary"])
    calls = []
    def unknown(*args):
        calls.append(args)
        raise service.AiendClientError("response lost", "OPEN_IMAGE_TRANSPORT", 502)
    monkeypatch.setattr(images, "generate_open_image", unknown)
    before = state(env)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    assert task.result_summary["_provider_job"]["reconciliation_manual_required"] is True
    GenerateService.execute_task(task.id)
    assert len(calls) == 1 and state(env) == before


@pytest.mark.parametrize("error", ["configuration", "checkpoint"])
def test_local_422_is_not_a_supplier_failure_receipt(environment, monkeypatch, error):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    from applications.hidata_backend.hidata_common_backend.src.service import provider_result_checkpoint as checkpoints
    env = environment
    task = prepare_accepted_task(env, monkeypatch, elapsed=10)
    before = state(env)
    def local_failure(*args, **kwargs):
        raise service.AiendClientError("local data unavailable", "OPEN_MEDIA_CONFIGURATION" if error == "configuration" else "CHECKPOINT_INVALID", 422)
    if error == "configuration":
        monkeypatch.setattr(service.aiend_client, "provider_job", local_failure)
    else:
        task.result_summary["_provider_job"].update(phase="completed", result={"_stored_result": "pointer"})
        task.save(update_fields=["result_summary"])
        monkeypatch.setattr(checkpoints, "restore_provider_result", local_failure)
    GenerateService.execute_task(task.id)
    task.refresh_from_db()
    assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    assert task.result_summary["_provider_job"]["reconciliation_required"] is True
    assert state(env) == before
