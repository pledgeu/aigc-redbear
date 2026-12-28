"""Failure and recovery on a new private PG cluster. No network, site DSN or live model."""

import argparse
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from threading import Barrier
from unittest import TestCase

from .. import stages
from ..verify import DDL


def exercise():
    from django.core.exceptions import PermissionDenied
    from django.db import DatabaseError, connection, connections
    from django.utils.timezone import now
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
        GenerateTask,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.open_generation_reads import (
        reconciliation_required,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import Caller
    from ..gateway import worker
    from ..tests import world

    raises = TestCase().assertRaises

    def read(query, *args):
        with connection.cursor() as cur:
            cur.execute(query, args)
            return cur.fetchone()

    def connect():
        connection.close()
        connection.settings_dict["USER"] = "hs_recovery_client"
        connection.settings_dict["OPTIONS"] = {
            "options": "-c search_path=pg_catalog,hs_mm_access,hidata_common,pg_temp -c statement_timeout=10000"
        }
        assert read(
            """SELECT current_database(),current_setting('listen_addresses'),session_user,rolsuper
               FROM pg_roles WHERE rolname=current_user"""
        ) == (stages.DB, "", "hs_recovery_client", False)

    def race(action):
        gate = Barrier(6, timeout=10)

        def contender(index):
            try:
                connect()
                gate.wait()
                return action(index)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(6) as pool:
            return list(pool.map(contender, range(6)))

    def begin(tag, retries=3, seconds=60, **options):
        order = world.submit(
            tag,
            enqueue=lambda pk: worker.enqueue(
                pk, deadline_at=now() + timedelta(seconds=seconds), max_retries=retries
            ),
            **options,
        )
        assert order.created and order.quoted_points == 13
        claim = worker.claim(order.task_id)
        assert claim.work == "submit"
        return claim, worker.Notice(claim.channel_id, tag, "terminal")

    def accepted(tag, **kw):
        claim, notice = begin(tag, **kw)
        worker.record_outcome(claim, state="accepted", upstream_id=tag)
        poll = worker.claim(claim.task_id)
        assert poll.work == "poll" and poll.upstream_id == tag and claim.submit_key == poll.submit_key
        return poll, notice

    def expire(claim):
        with connection.cursor() as cur:
            cur.execute(
                """UPDATE hs_mm.task_control SET lease_until=clock_timestamp()-interval '1 second'
                   WHERE task_id=%s AND lease_token=%s""",
                [claim.task_id, claim.token],
            )
            assert cur.rowcount == 1

    def review(claim, reason):
        assert worker.claim(claim.task_id) is None
        assert read(
            """SELECT c.step,c.last_error,r.state FROM hs_mm.task_control c
               JOIN hs_mm.reservations r USING(task_id)
               WHERE task_id=%s AND c.lease_token IS NULL AND c.next_run_at IS NULL""",
            claim.task_id,
        ) == ("review", reason, "held")
        assert reconciliation_required(GenerateTask.objects.get(pk=claim.task_id))
        assert read(
            "SELECT count(*) FROM hs_mm.audit_events WHERE object_id=%s AND event='reconciliation_required'",
            str(claim.request_id),
        ) == (1,)
        with raises(DatabaseError):
            world.release(claim.request_id, "unverified")
        with raises(ValueError):
            worker.release_unsubmitted(claim.task_id, actor_id=2, release=world.release)

    def failed(claim, *, sent=True):
        assert not worker.claim(claim.task_id)
        assert read(
            """SELECT t.status,t.cost_point,c.step,r.state,a.state FROM hs_mm.reservations r
               JOIN hs_mm.task_control c USING(task_id)
               JOIN hidata_common.generate_tasks t ON t.id=r.task_id
               LEFT JOIN hs_mm.attempts a ON a.request_id=r.request_id WHERE r.task_id=%s""",
            claim.task_id,
        ) == ("failed", 0, "done", "released", "failed" if sent else None)
        assert read(
            """SELECT count(*),sum(change_amount),
                 count(*) FILTER (WHERE transaction_type='task_refund' AND change_amount=13)
               FROM hidata_common.point_transactions WHERE related_type='generate_task' AND related_id=%s""",
            claim.task_id,
        ) == (2, 0, 1)
        assert read(
            """SELECT count(*),sum(delta_available),sum(delta_frozen) FROM hs_mm.reservation_events
               WHERE request_id=%s""",
            claim.request_id,
        ) == (2, 0, 0)
        assert not reconciliation_required(GenerateTask.objects.get(pk=claim.task_id))

    # Synthetic canonical payloads stand in for a verifier. The resolution
    # command below can only consume a row; it cannot assert its own status.
    def receive(notice, state="failed"):
        return worker.receive_callback(notice, event_type=state, verified_body=state.encode())

    connect()
    poll, notice = accepted("accepted-failure")
    assert receive(notice) and not receive(notice)
    with raises(ValueError):
        worker.receive_callback(notice, event_type="failed", verified_body=b"mutated")

    def crash_after_release(req, reason):
        assert world.release(req, reason) == "released"
        raise RuntimeError("crash before commit")

    reject = partial(worker.record_outcome, state="failed", notice=notice, error="upstream_failed")
    with raises(RuntimeError):
        reject(poll, release=crash_after_release)
    assert read(
        """SELECT a.state, i.state, r.state FROM hs_mm.attempts a JOIN hs_mm.callback_inbox i
             USING(channel_id,upstream_id) JOIN hs_mm.reservations r ON r.request_id=a.request_id
          WHERE a.id=%s""",
        poll.attempt_id,
    ) == ("accepted", "pending", "held")
    expire(poll)
    tickets = race(lambda _: worker.claim(poll.task_id))
    (recovered,) = [c for c in tickets if c]
    assert recovered.work == "poll" and recovered.submit_key == poll.submit_key
    with raises(worker.StaleClaim):
        reject(poll, release=world.release)
    reject(recovered, release=world.release)
    with raises(worker.StaleClaim):
        reject(recovered, release=world.release)
    assert not receive(notice)
    failed(poll)
    print("PASS rollback after release, six claimants, one poll winner, stale lease, one refund")

    poll, notice = accepted("poll-race")

    def interleave(index):
        if index == 0:
            return worker.record_outcome(poll, state="failed", error="upstream_failed", release=world.release)
        return receive(replace(notice, event_id=f"copy-{index}"))

    race(interleave)
    failed(poll)
    assert read(
        "SELECT count(*),bool_and(state='ignored') FROM hs_mm.callback_inbox WHERE attempt_id=%s",
        poll.attempt_id,
    ) == (5, True)
    print("PASS confirmed failure poll and five duplicate receipts leave one refund and no pending callback")

    poll, notice = accepted("accepted-timeout", retries=1)
    worker.record_outcome(poll, state="unknown")
    retry = worker.claim(poll.task_id)
    assert retry.work == "poll" and retry.upstream_id == notice.upstream_id
    worker.record_outcome(retry, state="unknown")
    review(poll, "poll_timeout")
    resolve = partial(worker.resolve_review_failure, poll.task_id, actor_id=2, notice=notice)
    with raises(ValueError):
        resolve()
    assert receive(notice)
    with raises(PermissionDenied):
        resolve(actor_id=1)
    for altered in (
        replace(notice, channel_id=2),
        replace(notice, upstream_id="foreign"),
        replace(notice, event_id="other"),
    ):
        with raises(ValueError):
            resolve(notice=altered)
    assert sorted(race(lambda _: resolve())) == [False] * 5 + [True]
    assert read(
        "SELECT count(*) FROM hs_mm.audit_events WHERE object_id=%s AND event='resolve_review_failure'",
        str(poll.request_id),
    ) == (1,)
    failed(poll)
    print("PASS poll timeout preserves job, fake or mismatched evidence refused, six resolvers, one release")

    queued = world.submit(
        "expired-before-submit",
        enqueue=lambda pk: worker.enqueue(pk, deadline_at=now() + timedelta(seconds=1)),
    )
    poll, notice = accepted("expired-poll", seconds=1.5)
    read(
        "SELECT pg_sleep(greatest(0, extract(epoch FROM deadline_at-clock_timestamp()))) FROM hs_mm.task_control WHERE task_id=%s",
        poll.task_id,
    )
    review(poll, "deadline")
    with raises(worker.StaleClaim):
        worker.record_outcome(poll, state="failed", error="late", release=world.release)
    assert receive(notice)
    assert worker.resolve_review_failure(poll.task_id, actor_id=2, notice=notice)
    failed(poll)
    assert worker.claim(queued.task_id) is None
    assert read("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", queued.request_id) == (0,)
    assert read("SELECT state FROM hs_mm.reservations WHERE request_id=%s", queued.request_id) == ("held",)
    worker.release_unsubmitted(queued.task_id, actor_id=2, release=world.release)
    failed(queued, sent=False)
    print("PASS elapsed deadline reports review, verified late failure resolves held points")

    poll, notice = accepted("recovered-storage")
    worker.record_outcome(poll, state="unknown")
    poll = worker.claim(poll.task_id)
    assert poll.work == "poll"
    assert receive(replace(notice, event_id="earlier"), "progress")
    worker.record_outcome(poll, state="succeeded")
    assert read(
        "SELECT state FROM hs_mm.callback_inbox WHERE upstream_id=%s",
        notice.upstream_id,
    ) == ("ignored",)
    lost = worker.claim(poll.task_id)
    assert lost.work == "store"
    expire(lost)
    store = worker.claim(poll.task_id)
    assert store.work == "store" and store.attempt_id == poll.attempt_id
    image = worker.prepare_output(store, role="result", mime="image/jpeg", size=128)
    assert worker.deliver(store, outputs=[image], settle=world.settle) == 7
    assert not receive(notice)
    assert read(
        "SELECT state FROM hs_mm.callback_inbox WHERE upstream_id=%s AND event_id='terminal'",
        notice.upstream_id,
    ) == ("review",)
    with raises(ValueError):
        worker.resolve_review_failure(poll.task_id, actor_id=2, notice=notice)
    assert read("SELECT balance,frozen_balance FROM hidata_common.user_point_accounts WHERE user_id=1") == (
        993,
        0,
    )
    print(
        "PASS interrupted storage recovered, captured once, late conflicting receipt cannot reverse success"
    )

    claim, notice = begin("lost-submit")
    expire(claim)
    unknown = worker.claim(claim.task_id)
    assert unknown.work == "reconcile" and unknown.submit_key == claim.submit_key
    worker.pause_for_review(unknown, "submission_unknown")
    review(unknown, "submission_unknown")
    assert receive(notice)
    with raises(ValueError):
        worker.resolve_review_failure(claim.task_id, actor_id=2, notice=notice)
    poll, notice = accepted("ambiguous-callback")
    assert receive(notice) and receive(replace(notice, event_id="different"), "succeeded")
    worker.record_outcome(poll, state="failed", notice=notice, error="failed", release=world.release)
    review(poll, "conflicting_outcome")
    with raises(ValueError):
        worker.resolve_review_failure(poll.task_id, actor_id=2, notice=notice)
    # The first app already has its two active holds. Use the same owner's
    # second app for the third unresolved task, retaining the real quota guards.
    poll, notice = accepted("storage-timeout", retries=0, caller=Caller(1, world.OTHER))
    worker.record_outcome(poll, state="succeeded")
    store = worker.claim(poll.task_id)
    expire(store)
    review(store, "stopped")
    assert not receive(notice)
    with raises(ValueError):
        worker.resolve_review_failure(store.task_id, actor_id=2, notice=notice)

    assert read("SELECT count(*),count(DISTINCT request_id) FROM hs_mm.attempts") == (8, 8)
    assert read("SELECT count(*) FROM hs_mm.reservations WHERE state='released'") == (5,)
    assert read("SELECT count(*) FROM hs_mm.reservations WHERE state='held'") == (3,)
    assert read("SELECT balance,frozen_balance FROM hidata_common.user_point_accounts WHERE user_id=1") == (
        954,
        39,
    )
    assert read("SELECT sum(change_amount) FROM hidata_common.point_transactions WHERE user_id=1") == (954,)
    print(
        "PASS unknown submit, conflict and lost store held for review. 9 orders, 8 attempts, 5 releases, 1 capture, 3 holds"
    )


def run(bindir, root):
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", LC_ALL="C", HOME=root, PGPASSFILE="/dev/null")
    data = Path(root) / "pg"
    args = ["-h", root, "-p", stages.PORT, "-U", stages.OWNER]

    def command(tool, *options):
        proc = subprocess.run([bindir / tool, *options], env=env, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr)
        return proc.stdout.strip()

    print(command("postgres", "--version"))
    command(
        "initdb",
        "-D",
        data,
        "-U",
        stages.OWNER,
        "--no-locale",
        "-E",
        "UTF8",
        "--auth-local=trust",
        "--auth-host=reject",
    )
    try:
        command(
            "pg_ctl",
            "-D",
            data,
            "-l",
            Path(root) / "pg.log",
            "-w",
            "-o",
            f"-h '' -k {root} -p {stages.PORT} -c unix_socket_permissions=0700",
            "start",
        )
        command("createdb", *args, stages.DB)
        stages.configure(root)
        stages.create_schema(root, True)
        from django.db import connection, connections
        from ..tests import world

        for name in (*DDL[1:], "roles/install"):
            command(
                "psql",
                *args,
                "-XqAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-d",
                stages.DB,
                "-v",
                f"target_db={stages.DB}",
                "-f",
                stages.HERE / (name + ".sql"),
            )
        world.catalogue()
        world.tariffs()
        with connection.cursor() as cur:
            cur.execute("CREATE ROLE hs_recovery_client LOGIN NOSUPERUSER NOBYPASSRLS")
            cur.execute("GRANT hs_mm_pilot TO hs_recovery_client WITH INHERIT TRUE, SET FALSE, ADMIN FALSE")
        exercise()
    finally:
        if "connections" in locals():
            connections.close_all()
        if (data / "postmaster.pid").exists():
            command("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", required=True, type=Path)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="hsmm-recovery-") as tmp:
        run(parser.parse_args().bindir.resolve(strict=True), tmp)
