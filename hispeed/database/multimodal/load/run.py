"""Concurrent Django/PG16–17 acceptance, worker and wallet load in a new private cluster."""

import argparse
import json
import logging
import math
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Barrier, BrokenBarrierError
from time import perf_counter
from typing import NamedTuple

from .. import stages
from ..verify import DDL
from .clients import create_accounts, enqueue, login, stage_success


class Sample(NamedTuple):
    ticket: object
    admission: float
    lifecycle: float
    simulated_failure: bool


def measure(samples):
    """Nearest rank, in milliseconds."""
    rows = sorted(samples)
    return {f"p{p}": round(rows[math.ceil(len(rows) * p / 100) - 1] * 1000, 2) for p in (50, 95, 99)}


def complete(ticket, job, fail):
    from ..gateway import worker
    from ..tests import world

    if fail:
        claim = worker.claim(ticket.task_id)
        assert claim.work == "submit" and not worker.claim(ticket.task_id)
        # An ambiguous submission must keep the same attempt until a definite outcome.
        worker.record_outcome(claim, state="unknown", error="timeout")
        retry = worker.claim(ticket.task_id)
        assert retry.work == "reconcile" and retry.submit_key == claim.submit_key
        worker.record_outcome(retry, state="failed", upstream_id=job, error="failed", release=world.release)
        assert world.release(ticket.request_id, "failed") == "released"
    else:
        store, obj, settle = stage_success(ticket, job)
        assert worker.deliver(store, outputs=[obj], settle=settle) == 7
        assert settle(ticket.request_id) == 7
    assert worker.claim(ticket.task_id) is None


def audit(owners, results, pairs, rounds):
    from django.db import connection

    from applications.hidata_backend.hidata_common_backend.src.service.generation_billing_audit import (
        GenerationBillingAuditService,
    )

    for pair in range(pairs):
        for left, right in zip(*results[2 * pair : 2 * pair + 2], strict=True):
            first, second = left.ticket, right.ticket
            assert first.created != second.created
            assert (first.request_id, first.task_id, first.task_number) == (
                second.request_id,
                second.task_id,
                second.task_number,
            )
    expected_failures = 0
    for account, owner in enumerate(owners):
        wave, pair = divmod(account, pairs)
        subset = results[2 * pair][wave * rounds : (wave + 1) * rounds]
        failed = sum(row.simulated_failure for row in subset)
        expected_failures += failed
        report = GenerationBillingAuditService.audit_user(owner.user_id)
        assert not report["issues"] and report["checked_task_count"] == rounds
        assert report["checked_transaction_count"] == rounds * 2
        assert (report["balance"], report["frozen_balance"]) == (1000 - 7 * (rounds - failed), 0)

    n = len(owners) * rounds
    succeeded = n - expected_failures
    with connection.cursor() as cur:
        cur.execute("""SELECT (SELECT count(*) FROM generate_tasks),
            (SELECT count(*) FROM open_generations),(SELECT count(*) FROM hs_mm.requests),
            (SELECT count(*) FROM hs_mm.reservations),(SELECT count(*) FROM hs_mm.attempts),
            (SELECT count(*) FROM hs_mm.task_control WHERE step='done' AND lease_token IS NULL),
            (SELECT count(*) FROM hs_mm.reservations WHERE state='released' AND charged_points=0),
            (SELECT count(*) FROM hs_mm.reservations WHERE state='captured' AND charged_points=7),
            (SELECT count(*) FROM generate_task_outputs),(SELECT count(*) FROM hs_mm.cost_receipts),
            (SELECT sum(known_cny) FROM hs_mm.request_report),
            (SELECT count(*) FROM hs_mm.reservation_events),
            (SELECT sum(delta_available) FROM hs_mm.reservation_events),
            (SELECT sum(delta_frozen) FROM hs_mm.reservation_events),
            (SELECT sum(amount) FROM hs_mm.line_amounts WHERE side='cost' AND currency='USD'),
            (SELECT sum(amount) FROM hs_mm.line_amounts WHERE side='sale' AND currency='CNY')""")
        assert cur.fetchone() == (n,) * 6 + (
            expected_failures,
            succeeded,
            succeeded,
            succeeded,
            succeeded * Decimal(".035"),
            2 * n,
            -7 * succeeded,
            0,
            succeeded * Decimal(".005"),
            succeeded * Decimal(".062"),
        )
    return dict(
        orders=n,
        successes=succeeded,
        simulated_failures=expected_failures,
        concurrent_replays=n,
        unexpected_errors=0,
        net_points=succeeded * 7,
        frozen_points=0,
        audit_mismatches=0,
    )


def exercise(pairs, rounds, waves):
    from django.db import connections

    from ..tests import world

    owners = create_accounts(pairs * waves)
    clock = []
    start = Barrier(2 * pairs + 1, timeout=30, action=lambda: clock.append(perf_counter()))
    gates = [Barrier(2, timeout=30) for _ in range(pairs)]

    def client(index):
        pair = index // 2
        gate = gates[pair]
        results = []
        try:
            login()
            start.wait()
            for i in range(rounds * waves):
                # Use another account in each wave without relaxing the per-app rate limit.
                account = pair + pairs * (i // rounds)
                fail = (account + i) % 5 == 0
                gate.wait()
                begin = perf_counter()
                ticket = world.submit(f"order-{i}", caller=owners[account], enqueue=enqueue)
                accepted = perf_counter()
                assert ticket.quoted_points == 13
                if ticket.created:
                    complete(ticket, f"offline-{account}-{i}", fail)
                results.append(Sample(ticket, accepted - begin, perf_counter() - begin, fail))
            return results
        except Exception:
            start.abort()
            gate.abort()
            raise
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2 * pairs) as pool:
        jobs = [pool.submit(client, i) for i in range(2 * pairs)]
        try:
            start.wait()
            results = [job.result() for job in jobs]
        except BrokenBarrierError:
            for job in jobs:
                error = job.exception()
                if error and not isinstance(error, BrokenBarrierError):
                    raise error
            raise
        elapsed = perf_counter() - clock[0]
    summary = audit(owners, results, pairs, rounds)
    rows = [row for client_results in results for row in client_results]
    return dict(
        clients=pairs * 2,
        accounts=len(owners),
        role="hs_mm_pilot",
        login="hs_load_client",
        **summary,
        seconds=round(elapsed, 3),
        orders_per_second=round(summary["orders"] / elapsed, 2),
        admission_ms=measure(row.admission for row in rows if row.ticket.created),
        replay_ms=measure(row.admission for row in rows if not row.ticket.created),
        lifecycle_ms=measure(row.lifecycle for row in rows if row.ticket.created),
    )


def reconcile(summary):
    """Replay each wallet's postings in commit order, including its opening grant."""
    from django.db import connection

    challenge = summary.get("contention", {})
    successes = summary["successes"] + challenge.get("recovered_orders", 0)
    released = summary["simulated_failures"] + challenge.get("confirmed_failures", 0)
    owners = summary["accounts"] + challenge.get("accounts", 0)
    orders = successes + released
    with connection.cursor() as cur:
        # Writers have to own the wallet row before allocating each transaction ID.
        # The first opening grant belongs to the untouched catalogue fixture.
        cur.execute("""
            WITH ledger AS (
                SELECT p.*,e.action,e.delta_available,e.recorded_by,e.frozen_after,e.balance_after AS snapshot,
                       r.user_id AS owner,r.task_id,
                       sum(p.change_amount) OVER history AS available,
                       sum(coalesce(e.delta_frozen,0)) OVER history AS frozen,
                       row_number() OVER (PARTITION BY p.user_id ORDER BY p.id DESC) AS latest
                FROM point_transactions p
                LEFT JOIN hs_mm.reservation_events e ON e.transaction_id=p.id
                LEFT JOIN hs_mm.reservations r ON r.request_id=e.request_id
                WINDOW history AS (PARTITION BY p.user_id ORDER BY p.id)
            )
            SELECT count(*),count(*) FILTER (WHERE action='hold'),
                   count(*) FILTER (WHERE action='release'),count(*) FILTER (WHERE action='capture'),
                   bool_and(available=balance_after AND available>=0 AND frozen>=0),
                   bool_and((owner=user_id AND task_id=related_id AND recorded_by='hs_load_client'
                          AND delta_available=change_amount AND snapshot=available AND frozen_after=frozen) IS TRUE)
                       FILTER (WHERE transaction_type<>'admin_adjust'),
                   count(*) FILTER (WHERE latest=1),
                   bool_and((available=w.balance AND frozen=0 AND w.frozen_balance=0) IS TRUE)
                       FILTER (WHERE latest=1)
            FROM ledger l LEFT JOIN user_point_accounts w USING(user_id)
        """)
        # Each request in this fixture has both a hold and a nonzero return.
        assert cur.fetchone() == (
            owners + 1 + 2 * orders,
            orders,
            released,
            successes,
            True,
            True,
            owners + 1,
            True,
        )
        cur.execute("""SELECT (SELECT count(*) FROM hs_mm.reservation_events),
                              (SELECT count(*) FROM hs_mm.task_control WHERE step='done' AND lease_token IS NULL),
                              (SELECT count(*) FROM hs_mm.reservations WHERE state='held'),
                              (SELECT count(*) FROM hs_mm.cost_receipts),
                              (SELECT count(*) FROM hs_mm.attempts),
                              (SELECT deadlocks FROM pg_stat_database WHERE datname=current_database())""")
        assert cur.fetchone() == (2 * orders, orders, 0, successes, orders, 0)
    return dict(
        accounts=owners,
        orders=orders,
        captures=successes,
        releases=released,
        wallet_events=orders * 2,
        net_points=successes * 7,
        frozen_points=0,
        deadlocks=0,
    )


def run(bindir, root, pairs, rounds, waves, contention=False):
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", LC_ALL="C", HOME=root, PGPASSFILE="/dev/null")
    data = Path(root) / "pg"
    conn = ["-h", root, "-p", stages.PORT, "-U", stages.OWNER]

    def command(tool, *args):
        proc = subprocess.run([bindir / tool, *args], env=env, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr)
        return proc.stdout.strip()

    version = command("postgres", "--version")
    if not any(f"(PostgreSQL) {v}." in version for v in (16, 17)):
        raise RuntimeError("Use PostgreSQL 16 or 17 for this benchmark")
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
        command("createdb", *conn, stages.DB)
        stages.configure(root)
        stages.create_schema(root, True)
        from django.db import connection, connections
        from ..tests import world

        def install(name):
            command(
                "psql",
                *conn,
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

        for name in DDL[1:]:
            install(name)
        world.catalogue()
        world.tariffs()
        install("roles/install")
        with connection.cursor() as cur:
            cur.execute("CREATE ROLE hs_load_client LOGIN NOSUPERUSER NOBYPASSRLS")
            cur.execute("GRANT hs_mm_pilot TO hs_load_client WITH INHERIT TRUE, SET FALSE, ADMIN FALSE")
        summary = dict(postgres=version, **exercise(pairs, rounds, waves))
        if contention:
            from .contention import contend

            summary["contention"] = contend(pairs // 2, waves)
        summary["reconciled"] = reconcile(summary)
        print(json.dumps(summary), flush=True)
    finally:
        if "connections" in locals():
            connections.close_all()
        if (data / "postmaster.pid").exists():
            command("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, choices=range(4, 9), default=8)
    parser.add_argument("--rounds", type=int, choices=range(5, 61, 5), default=30)
    parser.add_argument("--waves", type=int, choices=range(1, 11), default=1)
    parser.add_argument(
        "--contention", action="store_true", help="Also race distinct orders, budget and callbacks"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="hsmm-load-") as tmp:
        run(args.bindir.resolve(strict=True), tmp, args.pairs, args.rounds, args.waves, args.contention)
