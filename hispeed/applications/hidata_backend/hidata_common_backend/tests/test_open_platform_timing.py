"""Stage observations survive paid-task checkpoints, recovery and response filtering."""
from datetime import datetime, timedelta, timezone as utc_timezone
from types import SimpleNamespace

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    environment, make_app, auth,
)
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import (
    chain, publish, tick,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_timing import (
    TIMING_KEY, record_stage, record_task_stage,
)


def test_stage_metadata_is_bounded_and_preserves_first_observation():
    started = datetime(2026, 12, 3, tzinfo=utc_timezone.utc)
    original = {"public": 1}
    assert record_stage(original, "worker_started_at", at=started) == original
    prepared = record_stage(original, "request_received_at", at=started, create=True)
    prepared = record_stage(prepared, "submission_prepared_at", at=started + timedelta(milliseconds=125))
    replayed = record_stage(prepared, "request_received_at", at=started + timedelta(seconds=10))
    assert original == {"public": 1}
    assert replayed == prepared
    assert replayed[TIMING_KEY]["durations_ms"] == {"submission_prepare_ms": 125}
    # A clock moving backward does not produce negative or fabricated durations.
    skewed = record_stage(prepared, "task_committed_at", at=started - timedelta(seconds=1))
    assert "acceptance_ms" not in skewed[TIMING_KEY]["durations_ms"]
    task = SimpleNamespace(result_summary={"_provider_job": {"route": {"open_published_route": True}}})
    record_task_stage(task, "worker_started_at")
    assert "worker_started_at" in task.result_summary[TIMING_KEY]["events"]


def test_real_task_checkpoint_recovery_preserves_timing_and_keeps_it_private(chain, monkeypatch):
    env, manager, records, _, _ = chain
    publish(manager, "text_to_audio")
    _, key = make_app(env, "timed-customer")
    body = {"model": "media-v1", "prompt": "hello"}
    headers = {**auth(key), "Idempotency-Key": "timed-request"}
    accepted = env.external.post("/api/open/v1/generations", json=body, headers=headers)
    assert accepted.status_code == 202, accepted.text
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    initial = task.result_summary[TIMING_KEY]["events"].copy()
    assert {"request_received_at", "submission_prepared_at", "task_committed_at", "dispatch_started_at"} <= initial.keys()

    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    checkpoint = task.result_summary[TIMING_KEY]["events"].copy()
    assert {"worker_started_at", "upstream_submit_started_at", "upstream_accepted_at"} <= checkpoint.keys()

    upload = generation.oss_util.upload_url

    def broken_upload(**kwargs):
        raise OSError("temporary storage failure")

    monkeypatch.setattr(generation.oss_util, "upload_url", broken_upload)
    tick(task)
    assert task.status == "pending" and task.error_code == "PROVIDER_RECONCILIATION_REQUIRED"
    retained = task.result_summary[TIMING_KEY]["events"].copy()
    assert "result_observed_at" in retained and "output_persistence_started_at" in retained
    assert "output_persisted_at" not in retained
    supplier_calls = len(records)

    monkeypatch.setattr(generation.oss_util, "upload_url", upload)
    old = timezone.now() - timedelta(days=30)
    GenerateTask.objects.filter(pk=task.pk).update(started_at=old, updated_at=old)
    tick(task)
    assert task.status == "success"
    timing = task.result_summary[TIMING_KEY]
    assert all(timing["events"][stage] == value for stage, value in retained.items())
    assert {"output_persisted_at", "settlement_finished_at"} <= timing["events"].keys()
    assert "request_to_settlement_ms" in timing["durations_ms"]
    assert len(records) == supplier_calls
    # Public protocol and the original main-site detail serializer omit internal stages.
    result = env.external.get(accepted.json()["status_url"], headers=headers)
    assert TIMING_KEY not in result.text
    assert TIMING_KEY not in generation.GenerateService._build_task_detail(task).model_dump()
    assert TIMING_KEY not in generation.GenerateService._build_task_detail(task).model_dump()["result_summary"]
    assert env.external.post("/api/open/v1/generations", json=body, headers=headers).json()["task_id"] == task.task_id
    task.refresh_from_db()
    assert task.result_summary[TIMING_KEY] == timing


def test_submission_unknown_retains_checkpoint_without_refund_timing(chain):
    env, manager, records, state, _ = chain
    publish(manager, "text_to_audio")
    _, key = make_app(env, "timed-failure")
    accepted = env.external.post("/api/open/v1/generations", json={"model": "media-v1", "prompt": "hello"},
                                 headers={**auth(key), "Idempotency-Key": "timed-failure-request"})
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    state["unknown"] = True
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.status == "pending"
    assert task.result_summary["_provider_job"]["phase"] == "unknown"
    events = task.result_summary[TIMING_KEY]["events"]
    assert "upstream_submit_started_at" in events and "refund_finished_at" not in events
    assert "upstream_accepted_at" not in events and "result_observed_at" not in events
    assert len([record for record in records if record[0] == "POST"]) == 1


def test_existing_paid_id_recovery_does_not_invent_acceptance_time(chain):
    env, manager, _, _, _ = chain
    publish(manager, "text_to_audio")
    _, key = make_app(env, "old-paid-task")
    accepted = env.external.post("/api/open/v1/generations", json={"model": "media-v1", "prompt": "hello"},
                                 headers={**auth(key), "Idempotency-Key": "old-paid-task-request"})
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.provider_task_id
    # A task created before timing existed still has a durable, paid supplier ID.
    task.result_summary.pop(TIMING_KEY)
    task.save(update_fields=["result_summary"])
    tick(task)
    assert task.status == "success"
    events = task.result_summary[TIMING_KEY]["events"]
    assert "upstream_poll_started_at" in events and "result_observed_at" in events
    assert "upstream_accepted_at" not in events and "upstream_submit_started_at" not in events
    assert "accepted_to_result_observed_ms" not in task.result_summary[TIMING_KEY]["durations_ms"]


def test_synchronous_result_observation_precedes_compaction_and_has_no_acceptance(environment, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_image_connection_service
    from applications.hidata_backend.hidata_common_backend.src.service import provider_result_checkpoint

    _, key = make_app(environment, "synchronous-timing")
    accepted = environment.external.post("/api/open/v1/generations", json={"model": "image-v1", "prompt": "hello"},
                                         headers={**auth(key), "Idempotency-Key": "sync-timing-request"})
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    now = timezone.now()
    assert generation.GenerationMapper.claim_task_for_execution(task.pk, now - timedelta(days=1), claim_started_at=now) == 1
    task.refresh_from_db()
    monkeypatch.setattr(open_image_connection_service, "generate_open_image", lambda *_: {
        "images": [{"url": "https://result.example.test/image.png"}]})
    compacted = []

    def observe_compaction(result, **kwargs):
        assert "result_observed_at" in task.result_summary[TIMING_KEY]["events"]
        compacted.append(result)
        return result

    monkeypatch.setattr(provider_result_checkpoint, "compact_provider_result", observe_compaction)
    generation.GenerateService._advance_routed_generation(task)
    task.refresh_from_db()
    events = task.result_summary[TIMING_KEY]["events"]
    assert compacted
    assert "upstream_submit_started_at" in events and "result_observed_at" in events
    assert "upstream_accepted_at" not in events
    assert "accepted_to_result_observed_ms" not in task.result_summary[TIMING_KEY]["durations_ms"]
