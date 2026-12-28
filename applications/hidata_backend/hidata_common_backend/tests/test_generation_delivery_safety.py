"""Exercise the worker, legacy polling contract and ledger with disposable SQLite."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db import OperationalError, connections, transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    environment,  # noqa: F401 - disposable, network-blocked database fixture
)
from applications.hidata_backend.hidata_common_backend.src.controller.generation_controller import (
    generation_router,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask, GenerateTaskOutput, UserAsset,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    generation_service as service,
    provider_result_checkpoint as checkpoint,
)


@pytest.fixture
def delivery(environment, monkeypatch):  # noqa: F811
    env = environment
    env.client.app.include_router(generation_router)
    with connections["default"].schema_editor() as editor:
        editor.create_model(UserAsset)
    task = GenerateTask.objects.create(
        task_id="GTLEGACY01", user=env.user, model=env.model, task_type="text_to_image",
        idempotency_key="legacy-key-01", quoted_point=10, provider_task_id="paid-01",
    )
    blobs = {}
    monkeypatch.setattr(checkpoint, "_put_blob", blobs.__setitem__)
    read = Mock(side_effect=lambda key, size: blobs[key])
    monkeypatch.setattr(checkpoint, "_get_blob", read)
    result = checkpoint.compact_provider_result(
        {"images": [{"b64_json": "A" * (checkpoint.INLINE_LIMIT + 4)}]},
        user_id=task.user_id, task_id=task.id,
    )
    assert checkpoint.MARKER in result
    task.result_summary = {"_provider_job": {
        "phase": "completed", "provider_task_id": task.provider_task_id,
        "route": {"provider_code": "wavespeed", "model_code": env.model.code},
        "result": result,
    }}
    with transaction.atomic():
        task.save(update_fields=["result_summary"])
        service.GenerateService._freeze_points(task)
    provider = Mock(side_effect=AssertionError("must never resubmit or poll"))
    monkeypatch.setattr(service.aiend_client, "provider_job", provider)
    monkeypatch.setattr(service.aiend_client, "generate", provider)
    upload = Mock(return_value={
        "key": "outputs/01.png", "file_name": "01.png", "file_size": 12,
        "url": "https://media.invalid/01.png",
    })
    monkeypatch.setattr(service.oss_util, "upload_base64", upload)
    delete = Mock()
    monkeypatch.setattr(service, "remove_stored_file", delete)
    monkeypatch.setattr(service.PricingService, "calculate_settlement", lambda **_: SimpleNamespace(
        point=6, pricing_snapshot={"settlement_result": {}},
    ))
    yield SimpleNamespace(
        task=task, wallet=env.wallet, blobs=blobs, read=read, delete=delete, upload=upload,
        client=env.client,
    )
    provider.assert_not_called()


def check_reserved(d):
    d.task.refresh_from_db()
    d.wallet.refresh_from_db()
    assert d.task.status == "pending"
    assert (d.wallet.balance, d.wallet.frozen_balance) == (40, 10)
    assert PointTransaction.objects.get().metadata["status"] == "frozen"
    assert not GenerateTaskOutput.objects.exists() and not UserAsset.objects.exists()
    response = d.client.get("/api/generation/tasks/GTLEGACY01")
    assert response.status_code == 200, response.text
    body = response.json()
    manual = bool(d.task.result_summary["_provider_job"].get("reconciliation_manual_required"))
    assert body["reconciliation_manual_required"] is manual
    if manual:
        assert body["error_code"] == "RECONCILIATION_MANUAL_REQUIRED"
        assert "人工核对" in body["error_message"]
    assert (body["status"], body["task_id"], body["outputs"], body["result_summary"]) == (
        "pending", d.task.task_id, [], {},
    )


def check_delivered(d):
    # A second delivery after success must be a no-op.
    service.GenerateService.execute_task(d.task.id)
    d.task.refresh_from_db()
    d.wallet.refresh_from_db()
    assert (d.task.status, d.task.cost_point) == ("success", 6)
    assert (d.wallet.balance, d.wallet.frozen_balance) == (44, 0)
    assert list(PointTransaction.objects.order_by("id").values_list("change_amount", flat=True)) == [-10, 4]
    assert UserAsset.objects.get().file.status == 1
    output = GenerateTaskOutput.objects.get()
    response = d.client.get("/api/generation/tasks/GTLEGACY01")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["task_id"], body["outputs"][0]["file_id"]) == (
        "success", d.task.task_id, output.file_id,
    )
    assert body["reconciliation_manual_required"] is False
    assert checkpoint.MARKER not in response.text


@pytest.mark.parametrize("fault", ["outage", "corrupt"])
def test_restore_failure_reuses_original_result_without_refund(delivery, monkeypatch, fault):
    d = delivery
    saved = d.task.result_summary["_provider_job"]["result"]
    key = saved[checkpoint.MARKER]["key"]
    raw = d.blobs.pop(key)
    if fault == "corrupt":
        d.blobs[key] = b"X" * len(raw)
    service.GenerateService.execute_task(d.task.id)
    check_reserved(d)
    assert d.task.result_summary["_provider_job"]["result"] == saved
    d.blobs[key] = raw
    # No second read until the persisted retry deadline, even on duplicate delivery.
    service.GenerateService.execute_task(d.task.id)
    d.read.assert_called_once()
    d.upload.assert_not_called()
    now = timezone.now() + timedelta(minutes=3)
    monkeypatch.setattr(timezone, "now", lambda: now)
    assert service.GenerationMapper.list_dispatch_recovery_task_ids(now, 10) == [d.task.id]
    service.GenerateService.execute_task(d.task.id)
    check_delivered(d)
    assert d.read.call_count == 2
    d.upload.assert_called_once()
    d.delete.assert_not_called()


def test_delivery_backoff_is_persisted_and_capped(delivery, monkeypatch):
    d = delivery
    d.read.side_effect = TimeoutError()
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    for delay in (60, 120, 240, 480, 900, 900):
        service.GenerateService.execute_task(d.task.id)
        d.task.refresh_from_db()
        assert d.task.result_summary["_provider_job"]["next_poll_at"] == now.timestamp() + delay
        now += timedelta(seconds=delay)
    check_reserved(d)
    assert d.read.call_count == 6
    d.upload.assert_not_called()


def test_exhausted_storage_retries_flag_reconciliation_without_refund(delivery, monkeypatch):
    d = delivery
    d.read.side_effect = TimeoutError()
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    for _ in range(12):
        service.GenerateService.execute_task(d.task.id)
        now += timedelta(minutes=15)
    check_reserved(d)
    job = d.task.result_summary["_provider_job"]
    assert job["delivery_failures"] == 12
    assert job["reconciliation_manual_required"] and "next_poll_at" not in job
    assert not service.GenerationMapper.list_dispatch_recovery_task_ids(now, 10)
    service.GenerateService.execute_task(d.task.id)
    assert d.read.call_count == 12
    d.upload.assert_not_called()
    d.delete.assert_not_called()


def test_concurrent_redelivery_settles_only_one_claim(delivery, monkeypatch):
    d = delivery
    workers = 8
    start = Barrier(workers, timeout=10)
    claimed = Barrier(workers, timeout=10)
    claim = service.GenerationMapper.claim_task_for_execution

    def synchronized_claim(**kwargs):
        start.wait()
        won = claim(**kwargs)
        # Finish the competing atomic UPDATEs before any worker can settle.
        # This checks claim exclusion, not PostgreSQL row lock behavior.
        claimed.wait()
        return won

    with monkeypatch.context() as scoped:
        scoped.setattr(service.GenerationMapper, "claim_task_for_execution", synchronized_claim)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(service.GenerateService.execute_task, [d.task.id] * workers))
    check_delivered(d)
    d.read.assert_called_once()
    d.upload.assert_called_once()
    d.delete.assert_not_called()


def test_missing_completed_result_cannot_trigger_a_new_paid_submission(delivery):
    d = delivery
    job = d.task.result_summary["_provider_job"]
    del job["result"], job["provider_task_id"]
    d.task.provider_task_id = None
    d.task.save(update_fields=["result_summary", "provider_task_id"])
    service.GenerateService.execute_task(d.task.id)
    check_reserved(d)
    assert d.task.result_summary["_provider_job"]["reconciliation_manual_required"] is True
    future = timezone.now() + timedelta(days=1)
    assert not service.GenerationMapper.list_dispatch_recovery_task_ids(future, 10)
    d.read.assert_not_called()


def test_lost_commit_response_never_deletes_a_delivered_asset(delivery, monkeypatch):
    d = delivery
    connection = connections["default"]
    commit = connection._commit
    injected = []

    def lost_response():
        commit()
        if not injected:
            injected.append(True)
            raise OperationalError("connection dropped after COMMIT")

    monkeypatch.setattr(connection, "_commit", lost_response)
    service.GenerateService.execute_task(d.task.id)
    assert injected
    d.delete.assert_not_called()
    d.upload.assert_called_once()
    check_delivered(d)


def test_precommit_failure_removes_only_the_rolled_back_upload(delivery, monkeypatch):
    d = delivery
    with monkeypatch.context() as scoped:
        scoped.setattr(service.GenerationMapper, "mark_task_success", Mock(side_effect=OperationalError()))
        service.GenerateService.execute_task(d.task.id)
    check_reserved(d)
    d.delete.assert_called_once()
    assert d.delete.call_args.args[0].storage_path == "outputs/01.png"
    now = timezone.now() + timedelta(minutes=3)
    monkeypatch.setattr(timezone, "now", lambda: now)
    service.GenerateService.execute_task(d.task.id)
    check_delivered(d)
    assert d.upload.call_count == 2
    d.delete.assert_called_once()

@pytest.mark.parametrize("route", [
    {"open_published_route": True}, {"open_media_connection_id": 1}, {"open_image_connection_id": 1},
])
@pytest.mark.parametrize("fault", ["missing", "unreachable", "recovered"])
def test_completed_published_job_uses_bounded_delivery_without_resubmission(
    delivery, monkeypatch, route, fault
):
    d = delivery
    job = d.task.result_summary["_provider_job"]
    job["route"].update(route)
    if fault == "missing":
        del job["result"]
    d.task.save(update_fields=["result_summary"])
    restored = d.read.side_effect
    d.read.side_effect = OSError("offline")
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    limit = 1 if fault == "missing" else 12
    for attempt in range(1, limit + 1):
        service.GenerateService.execute_task(d.task.id)
        check_reserved(d)
        saved = d.task.result_summary["_provider_job"]
        assert saved["provider_task_id"] == "paid-01"
        assert saved["delivery_failures"] == attempt
        assert saved["reconciliation_required"] is True
        assert saved["reconciliation_manual_required"] is (attempt == limit)
        if attempt < limit:
            assert saved["next_poll_at"] == now.timestamp() + min(900, 60 * 2 ** (attempt - 1))
        now += timedelta(minutes=15)
        if fault == "recovered":
            d.read.side_effect = restored
            service.GenerateService.execute_task(d.task.id)
            check_delivered(d)
            assert d.read.call_count == 2
            d.upload.assert_called_once()
            return
    assert "next_poll_at" not in saved
    assert not service.GenerationMapper.list_dispatch_recovery_task_ids(now, 10)
    service.GenerateService.execute_task(d.task.id)
    assert d.read.call_count == (0 if fault == "missing" else 12)
    check_reserved(d)
    d.upload.assert_not_called()


@pytest.mark.parametrize("fault", ["second_upload", "quota", "lost_claim"])
def test_multi_image_staging_compensates_only_its_attempt(delivery, monkeypatch, fault):
    from applications.hidata_backend.hidata_common_backend.src.service import storage_quota_service

    d = delivery
    job = d.task.result_summary["_provider_job"]
    job["result"] = {"images": [{"b64_json": "one"}, {"b64_json": "two"}]}
    d.task.save(update_fields=["result_summary"])
    uploaded, removed = [], []

    def transfer(**kwargs):
        assert not connections["default"].in_atomic_block
        index = len(uploaded)
        if index == 1 and fault == "second_upload":
            raise OSError("storage interrupted")
        if index == 1 and fault == "lost_claim":
            # Another worker has acquired the lease during transfer.
            GenerateTask.objects.filter(pk=d.task.pk).update(started_at=timezone.now() + timedelta(seconds=10))
        key = f"outputs/attempt-{index}.png"
        uploaded.append(key)
        return {"key": key, "file_name": f"{index}.png", "file_size": 12,
                "url": f"https://media.invalid/{index}.png"}

    def cleanup(file):
        assert not connections["default"].in_atomic_block
        removed.append(file.storage_path)

    d.delete.side_effect = cleanup
    d.upload.side_effect = transfer
    with monkeypatch.context() as scoped:
        if fault == "quota":
            scoped.setattr(storage_quota_service, "ensure_storage_available",
                           Mock(side_effect=[None, RuntimeError("insufficient space")]))
        service.GenerateService.execute_task(d.task.pk)
    d.task.refresh_from_db()
    d.wallet.refresh_from_db()
    assert uploaded == removed and len(removed) == (1 if fault == "second_upload" else 2)
    assert not service.File.objects.exists() and not GenerateTaskOutput.objects.exists()
    assert (d.wallet.balance, d.wallet.frozen_balance) == (40, 10)
    assert d.task.result_summary["_provider_job"]["result"] == job["result"]
    if fault == "lost_claim":
        assert d.task.status == "processing" and "delivery_failures" not in d.task.result_summary["_provider_job"]
    else:
        assert d.task.status == "pending"
    d.upload.side_effect = [
        {"key": f"outputs/retry-{i}.png", "file_name": f"{i}.png", "file_size": 12,
         "url": f"https://media.invalid/retry-{i}.png"}
        for i in range(2)
    ]
    later = timezone.now() + timedelta(days=1)
    monkeypatch.setattr(timezone, "now", lambda: later)
    service.GenerateService.execute_task(d.task.pk)
    service.GenerateService.execute_task(d.task.pk)
    d.task.refresh_from_db()
    d.wallet.refresh_from_db()
    assert d.task.status == "success" and (d.wallet.balance, d.wallet.frozen_balance) == (44, 0)
    assert list(GenerateTaskOutput.objects.order_by("sort_order").values_list("file__storage_path", flat=True)) == [
        "outputs/retry-0.png", "outputs/retry-1.png",
    ]
    assert removed == uploaded
    assert UserAsset.objects.count() == 2 and PointTransaction.objects.count() == 2
