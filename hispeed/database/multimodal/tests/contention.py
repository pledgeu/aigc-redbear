"""P1. Race real submissions on the isolated stages.py database, then audit old read paths."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.db import connection, connections, transaction

from applications.hidata_backend.hidata_common_backend.src.service.generation_billing_audit import (
    GenerationBillingAuditService,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_generation_reads import (
    history,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import (
    Caller,
    keys,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from database.multimodal.tests import world


def _isolated():
    cfg = connection.settings_dict
    if (
        cfg["NAME"] != "hsmm_lab_django"
        or cfg["USER"] != "hsmm_stage_owner"
        or not str(cfg["HOST"]).startswith("/tmp/hsmm-django-")
    ):
        raise RuntimeError("Use the disposable Django stages runner")
    with connection.cursor() as cur:
        cur.execute("""SELECT current_database(), current_user, current_setting('unix_socket_directories'),
                              current_setting('listen_addresses'), inet_server_addr()""")
        if cur.fetchone() != (cfg["NAME"], cfg["USER"], cfg["HOST"], "", None) or connection.in_atomic_block:
            raise RuntimeError("The concurrency check requires the private socket and a top-level connection")


def _race(tags, enqueue):
    gate = Barrier(len(tags), timeout=15)

    def submit(tag):
        try:
            _isolated()
            gate.wait()
            try:
                return world.submit(tag, enqueue=enqueue)
            except BusinessException as exc:
                if exc.status_code != 429 or getattr(exc, "retry_after", None) != 5:
                    raise
                return None
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(tags)) as pool:
        return list(pool.map(submit, tags))


def _audit(receipts, held):
    """Compare the original API and audit views with all committed extension rows."""
    caller = Caller(1, world.APP, world.KEY)
    count = len(receipts)
    frozen = 13 * len(held)
    legacy = history(caller, model_id="x", limit=20, offset=0)
    assert legacy["total"] == len(legacy["items"]) == count
    expected = {r.task_number: ("queued" if r.request_id in held else "cancelled") for r in receipts}
    assert {item["task_id"]: item["status"] for item in legacy["items"]} == expected
    assert all(item["quoted_points"] == 13 and item["charged_points"] == 0 for item in legacy["items"])

    (key,) = keys(caller)["items"]
    assert str(key["id"]) == str(world.KEY)
    assert (key["request_count"], key["charged_points"]) == (count, 0)
    assert Decimal(key["spent_cny"]) == 0 and Decimal(key["reserved_cny"]) == Decimal(frozen) / 100
    assert Decimal(key["remaining_cny"]) == 10 - Decimal(frozen) / 100
    audit = GenerationBillingAuditService.audit_user(1)
    assert not audit["issues"], audit["issues"]
    assert audit["checked_task_count"] == count
    assert audit["checked_transaction_count"] == count * 2 - len(held)
    assert (audit["balance"], audit["frozen_balance"]) == (1000 - frozen, frozen)
    with connection.cursor() as cur:
        # Include unlinked GTs, provisional idempotency keys and orphaned holds in the checks.
        cur.execute("""SELECT (SELECT count(*) FROM hidata_common.generate_tasks),
                              (SELECT count(*) FROM hidata_common.open_generations),
                              (SELECT count(*) FROM hs_mm.requests),
                              (SELECT count(*) FROM hs_mm.reservations)""")
        assert cur.fetchone() == (count,) * 4
        cur.execute(
            """SELECT request_id, task_id, state, quoted_points, charged_points FROM hs_mm.reservations"""
        )
        assert set(cur.fetchall()) == {
            (r.request_id, r.task_id, "held" if r.request_id in held else "released", 13, 0) for r in receipts
        }
        cur.execute("""SELECT count(*), coalesce(sum(delta_available),0), coalesce(sum(delta_frozen),0)
                       FROM hs_mm.reservation_events""")
        assert cur.fetchone() == (count * 2 - len(held), -frozen, frozen)


def run():
    _isolated()
    _audit([], set())
    notifications = []

    def enqueue(task_id):
        # The worker's durable intent belongs to acceptance. Only the wake-up waits for commit.
        assert connection.in_atomic_block
        with connection.cursor() as cur:
            cur.execute("SELECT state FROM hs_mm.reservations WHERE task_id=%s", [task_id])
            assert cur.fetchone() == ("held",)
        transaction.on_commit(lambda: notifications.append(task_id))
        return True

    # Eight independent database connections for the same key must observe one GT and one hold.
    same = _race(["race-same"] * 8, enqueue)
    assert all(same) and sum(r.created for r in same) == 1
    assert len({(r.request_id, r.task_id, r.task_number) for r in same}) == 1
    first = same[0]
    from uuid import uuid4

    from django.utils.timezone import now

    from database.multimodal.gateway.billing import record_http

    # One logical request, 8 HTTP transports, each log event may itself be retried.
    for idx in range(8):
        telemetry = dict(
            occurred_at=now(),
            trace_id=uuid4(),
            kind="submit",
            outcome="accepted" if idx == 0 else "replayed",
            http_status=200,
            elapsed_ms=8,
            request_id=first.request_id,
            first_ms=6,
        )
        assert record_http(**telemetry) and not record_http(**telemetry)
    with connection.cursor() as cur:
        cur.execute("SELECT count(*),count(DISTINCT request_id) FROM hs_mm.http_logs")
        assert cur.fetchone() == (8, 1)
    assert notifications == [first.task_id]
    _audit([first], {first.request_id})

    # One application slot remains. Losers cannot keep even an unlinked idempotency row.
    tags = [f"race-unique-{n}" for n in range(8)]
    outcomes = _race(tags, enqueue)
    (second,) = [r for r in outcomes if r is not None]
    assert second.created and second.request_id != first.request_id
    failed_tag = tags[outcomes.index(None)]
    replay = world.submit("race-same", enqueue=enqueue)
    assert not replay.created and replay.request_id == first.request_id
    assert notifications == [first.task_id, second.task_id]
    _audit([first, second], {first.request_id, second.request_id})

    world.release(first.request_id, "cancelled")
    # Roll back after a successful hold. Neither the GT nor the on-commit callback may escape.
    with transaction.atomic():
        tentative = world.submit(failed_tag, enqueue=enqueue)
        assert tentative.created
        transaction.set_rollback(True)
    assert notifications == [first.task_id, second.task_id]
    _audit([first, second], {second.request_id})

    third = world.submit(failed_tag, enqueue=enqueue)
    assert third.created and notifications == [first.task_id, second.task_id, third.task_id]
    world.release(second.request_id, "cancelled")
    world.release(third.request_id, "cancelled")
    _audit([first, second, third], set())
    print(
        "PASS Django 8 same-key and 8 distinct submissions, quota rollback, retry and post-commit dispatch,"
        " original history, key totals and wallet audit (1000 available, 0 held)",
        flush=True,
    )
