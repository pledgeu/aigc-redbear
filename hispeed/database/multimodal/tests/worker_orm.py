"""P2 integration checks in stages.py's disposable Django database only."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from functools import partial
from threading import Barrier
from unittest import TestCase
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import connection, connections
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApplicationFile,
    OpenGeneration,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import (
    OpenWebhookConfig,
    OpenWebhookDelivery,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    GenerationRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_admission as admission,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_webhook_service as hooks,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import (
    Caller,
)
from database.multimodal.gateway import media, worker
from database.multimodal.gateway.metering import Item
from database.multimodal.tests import world


def _enqueue(task_id):
    return worker.enqueue(task_id, deadline_at=timezone.now() + timedelta(hours=1))


def _row(sql, *args):
    with connection.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone()


def _race(task_id):
    start = Barrier(6, timeout=10)

    def compete(_):
        try:
            start.wait()
            return worker.claim(task_id)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=6) as pool:
        claims = [ticket for ticket in pool.map(compete, range(6)) if ticket]
    assert len(claims) == 1
    return claims[0]


def _cancel_race():
    cancel = partial(worker.cancel_pending, Caller(1, world.APP, world.KEY), client_ip="192.0.2.1")
    one = world.submit("cancel-before", enqueue=_enqueue)
    with TestCase().assertRaises(PermissionDenied):
        worker.cancel_pending(Caller(1, world.OTHER), one.task_number)
    assert cancel(one.task_number) and not cancel(one.task_number)
    assert worker.claim(one.task_id) is None
    assert _row("SELECT status FROM hidata_common.generate_tasks WHERE id=%s", one.task_id) == ("cancelled",)
    assert _row("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", one.request_id) == (0,)
    assert _row("SELECT count(*) FROM hs_mm.audit_events WHERE event='cancel_pending'") == (1,)

    two = world.submit("cancel-race", enqueue=_enqueue)
    gate = Barrier(2, timeout=10)

    def compete(action, value):
        try:
            gate.wait()
            return action(value)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        job = pool.submit(compete, worker.claim, two.task_id)
        cancelled = pool.submit(compete, cancel, two.task_number).result()
        claim = job.result()
    assert cancelled == (claim is None)
    assert not cancel(two.task_number)
    assert _row("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", two.request_id) == (
        int(not cancelled),
    )
    if claim:
        assert claim.work == "submit"
        assert _row("SELECT state FROM hs_mm.reservations WHERE task_id=%s", two.task_id) == ("held",)
        worker.record_outcome(
            claim, state="failed", upstream_id="cancel-lost", error="upstream_failure", release=world.release
        )
    for order in (one, two):
        assert _row(
            "SELECT count(*) FROM hs_mm.reservation_events WHERE request_id=%s AND action='release'",
            order.request_id,
        ) == (1,)


def _outbound(order):
    initial = OpenWebhookDelivery.objects.get(generation_id=order.request_id, status="awaiting")
    hooks._materialize(initial.pk)
    delivery = hooks._claim(initial.pk, hooks._queue(initial.pk))
    data = json.loads(delivery.payload)["data"]
    assert data["task_id"] == order.task_number and data["charged_points"] == 7
    assert len(data["outputs"]) == 1
    args = dict(
        token=delivery.lease_token, event_type=delivery.event_type, delivery_id=delivery.pk, attempt_no=1
    )
    assert worker.begin_delivery(**args) and not worker.begin_delivery(**args)
    assert worker.finish_delivery(delivery.lease_token, http_status=204)
    assert not worker.finish_delivery(delivery.lease_token, http_status=204)
    with TestCase().assertRaises(ValueError):
        worker.finish_delivery(delivery.lease_token, http_status=500, error="http_error")

    link = OpenGeneration.objects.get(pk=order.request_id)
    token = uuid4()
    link.snapshot["_seedance_callback"] = {
        "lease": token.hex,
        "attempt": 1,
        "due": int(timezone.now().timestamp()) + 60,
    }
    link.save(update_fields=["snapshot"])
    args = dict(token=token, event_type="succeeded", generation_id=order.request_id, attempt_no=1)
    assert worker.begin_delivery(**args) and not worker.begin_delivery(**args)
    assert worker.finish_delivery(token, error="network_timeout")
    assert _row("SELECT count(*) FROM hs_mm.delivery_attempts WHERE finished_at IS NOT NULL") == (2,)


def _with_input(tag, file_id):
    return world.submit(
        tag,
        enqueue=_enqueue,
        body=GenerationRequest(
            model="x",
            prompt="sample",
            input_files=[dict(file_id=file_id, role="reference_image")],
            parameters={"quality": "hd", "max_images": 2},
            max_points=20,
        ),
        bind_inputs=partial(
            media.bind_inputs, role_map={"reference_image": "reference"}, client_ip="192.0.2.1"
        ),
        bounds=(
            Item("in", "prompt", "text"),
            Item("in", "reference", "image", width_px=1024, height_px=1024),
            Item("out", "result", "image", quality="hd"),
            Item("out", "result", "image", quality="hd"),
        ),
    )


def _restricted_failover():
    config = SystemConfig.objects.create(
        config_key=admission.CONFIG_KEY, config_value={"revision": 1, "providers": {"p2": {"concurrency": 2}}}
    )
    for revision, restricted in enumerate(("p2", "p1"), start=1):
        config.config_value = {"revision": revision, "providers": {restricted: {"concurrency": 2}}}
        config.save(update_fields=["config_value"])
        order = world.submit("no-bypass-" + restricted, enqueue=_enqueue)
        main = worker.claim(order.task_id)
        assert main.channel_id == 1
        worker.record_outcome(main, state="rejected", error="busy")
        assert worker.claim(order.task_id) is None
        assert _row(
            """SELECT c.step,c.last_error,r.state FROM hs_mm.task_control c
                       JOIN hs_mm.reservations r USING(task_id) WHERE task_id=%s""",
            order.task_id,
        ) == ("review", "provider_quota", "held")
        assert _row("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", order.request_id) == (1,)
        # Simulate explicit reconciliation after confirming the sole attempt was rejected.
        worker.release_unsubmitted(order.task_id, actor_id=2, release=world.release)


def run():
    if _row("SELECT current_database(),current_setting('listen_addresses')") != ("hsmm_lab_django", ""):
        raise RuntimeError("Isolated Django lab required")
    raises = TestCase().assertRaises
    OpenWebhookConfig.objects.create(
        application_id=world.APP,
        version=1,
        enabled=True,
        url="https://example.invalid/hook",
        encrypted_key="fixture",
    )
    order = world.submit("worker-1", enqueue=_enqueue)
    assert order.created and not _enqueue(order.task_id)
    assert not world.submit("worker-1", enqueue=_enqueue).created
    first = _race(order.task_id)
    assert first.work == "submit" and first.channel_id == 1
    assert not worker.cancel_pending(
        Caller(1, world.APP, world.KEY), order.task_number, client_ip="192.0.2.1"
    )
    assert GenerateTask.objects.get(pk=order.task_id).status == "processing"
    worker.record_outcome(first, state="rejected", error="busy", http_status=429)
    second = worker.claim(order.task_id)
    assert second.work == "submit" and second.channel_id == 2 and second.submit_key != first.submit_key
    worker.record_outcome(second, state="unknown", error="network_timeout")
    with raises(ValueError):
        worker.release_unsubmitted(order.task_id, actor_id=2, release=world.release)
    with raises(worker.StaleClaim):
        worker.record_outcome(second, state="succeeded", upstream_id="stale")
    check = worker.claim(order.task_id)
    assert check.work == "reconcile" and check.submit_key == second.submit_key
    assert _row("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", order.request_id) == (2,)
    # A signed receipt arrives before our first authoritative job lookup.
    notice = worker.Notice(2, "remote-2", "done-1")
    event = dict(event_type="succeeded", verified_body=b'{"state":"succeeded"}')
    assert worker.receive_callback(notice, **event)
    assert not worker.receive_callback(notice, **event)
    with raises(ValueError):
        worker.receive_callback(notice, event_type="succeeded", verified_body=b"different")
    worker.record_outcome(check, state="accepted", upstream_id="remote-2")
    poll = worker.claim(order.task_id)
    assert poll.work == "poll" and poll.upstream_id == "remote-2"
    with raises(ValueError):
        worker.record_outcome(poll, state="succeeded", upstream_id="different")
    worker.record_outcome(poll, state="succeeded", notice=notice)
    assert _row("SELECT state,attempt_id FROM hs_mm.callback_inbox WHERE event_id='done-1'") == (
        "applied",
        second.attempt_id,
    )
    assert not worker.receive_callback(replace(notice, event_id="done-2"), **event)
    assert _row("SELECT state FROM hs_mm.callback_inbox WHERE event_id='done-2'") == ("ignored",)
    store = worker.claim(order.task_id)
    assert store.work == "store"
    with raises(ValueError):
        worker.prepare_output(store, role="result", mime="video/mp4", size=128)
    image = worker.prepare_output(store, role="result", mime="image/png", size=128)
    assert File.objects.get(pk=image.file_id).status == 0
    with raises(ValueError):
        worker.deliver(store, outputs=[], settle=world.settle)
    with raises(PermissionDenied):
        worker.deliver(store, outputs=[replace(image, object_key="forged")], settle=world.settle)
    assert _row("SELECT state FROM hs_mm.reservations WHERE task_id=%s", order.task_id) == ("held",)
    assert not GenerateTaskOutput.objects.filter(task_id=order.task_id).exists()
    assert UserPointAccount.objects.get(user_id=1).frozen_balance == 13
    worker.deliver(store, outputs=[image], settle=world.settle)
    with raises(worker.StaleClaim):
        worker.deliver(store, outputs=[image], settle=world.settle)
    gt = GenerateTask.objects.get(pk=order.task_id)
    assert gt.task_id == order.task_number and gt.status == "success" and gt.cost_point == 7
    assert gt.provider_task_id == "remote-2" and gt.started_at and gt.finished_at
    assert worker.claim(gt.pk) is None
    assert GenerateTaskOutput.objects.get(task_id=gt.pk).file_id == image.file_id
    caller = dict(user_id=1, application_id=world.APP, key_id=world.KEY, model="x", client_ip="192.0.2.1")
    result = media.authorized_file(image.file_id, **caller)
    assert result.storage_path == image.object_key and not result.public_url
    with raises(PermissionDenied):
        media.authorized_file(image.file_id, **(caller | dict(application_id=world.OTHER, key_id=None)))

    _outbound(order)
    upload = File.objects.create(
        user_id=1,
        file_name="input.png",
        file_type="image",
        file_size=128,
        storage_type="oss",
        storage_path=f"hidata_ai/users/1/images/{uuid4().hex}.png",
    )
    OpenApplicationFile.objects.create(file=upload, application_id=world.APP)
    media.register_upload(upload.id, application_id=world.APP)
    assert media.authorized_file(upload.id, **(caller | dict(key_id=None))) == upload
    count = GenerateTask.objects.count()
    with raises(PermissionDenied):
        _with_input("no-private-input", upload.pk)
    assert GenerateTask.objects.count() == count
    # Simulate a missing relation after deletion, before any provider POST.
    lost = _with_input("worker-lost", image.file_id)
    with connection.cursor() as cur:
        cur.execute("DELETE FROM hs_mm.request_files WHERE request_id=%s", [lost.request_id])
    assert worker.claim(lost.task_id) is None
    assert _row("SELECT last_error FROM hs_mm.task_control WHERE task_id=%s", lost.task_id) == (
        "input_unavailable",
    )
    worker.release_unsubmitted(lost.task_id, actor_id=2, release=world.release)
    failed = _with_input("worker-2", image.file_id)
    ticket = worker.claim(failed.task_id)
    expired = _with_input("worker-3", image.file_id)
    with connection.cursor() as cur:
        cur.execute(
            "UPDATE hs_mm.file_policies SET expires_at=now()-interval '1 day' WHERE file_id=%s",
            [image.file_id],
        )
    with raises(PermissionDenied):
        media.authorized_file(image.file_id, **caller)
    assert worker.claim(expired.task_id) is None
    assert _row("SELECT step,last_error FROM hs_mm.task_control WHERE task_id=%s", expired.task_id) == (
        "review",
        "input_unavailable",
    )
    assert _row("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", expired.request_id) == (0,)
    with raises(PermissionDenied):
        worker.release_unsubmitted(expired.task_id, actor_id=1, release=world.release)
    worker.release_unsubmitted(expired.task_id, actor_id=2, release=world.release)
    with raises(ValueError):
        worker.release_unsubmitted(expired.task_id, actor_id=2, release=world.release)
    with connection.cursor() as cur:
        cur.execute(
            "UPDATE hs_mm.task_control SET lease_until=now()-interval '1 second' WHERE task_id=%s",
            [ticket.task_id],
        )
    with raises(worker.StaleClaim):
        worker.record_outcome(ticket, state="succeeded", upstream_id="late")
    recover = worker.claim(failed.task_id)
    assert recover.work == "reconcile" and recover.attempt_id == ticket.attempt_id
    worker.record_outcome(
        recover, state="failed", upstream_id="confirmed", error="upstream_failure", release=world.release
    )
    assert _row("SELECT step FROM hs_mm.task_control WHERE task_id=%s", ticket.task_id) == ("done",)
    assert GenerateTask.objects.get(pk=ticket.task_id).status == "failed"
    _cancel_race()
    _restricted_failover()
    assert UserPointAccount.objects.values_list("balance", "frozen_balance").get(user_id=1) == (993, 0)
    assert _row(
        "SELECT count(*) FROM hs_mm.audit_events WHERE actor_id=2 AND event='release_unsubmitted'"
    ) == (4,)
    assert _row("SELECT count(*) FROM hs_mm.task_control WHERE step<>'done'") == (0,)
    print(
        "PASS claim and cancellation races, restricted failover, replay, private files, atomic delivery, release and legacy webhook leases"
    )
