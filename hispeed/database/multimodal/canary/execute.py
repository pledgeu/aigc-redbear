"""A private, single-batch worker. Each invocation reads only enrolled controls."""

import json
import os
import time
from functools import partial
from pathlib import Path


def _failed_before_send(pk, req):
    from django.db import connection, transaction
    from ..gateway import billing

    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SELECT hs_mm.lock_task(%s)", [req])
        cur.execute(
            """UPDATE hs_mm.task_control w SET step='done',next_run_at=NULL,last_error='internal_fault'
               FROM hs_mm.reservations r JOIN hs_mm.requests q ON q.id=r.request_id
               JOIN hs_mm.canary_slots s USING(capability_id)
               WHERE w.task_id=r.task_id AND w.task_id=%s AND r.request_id=%s AND s.slot='fault'
                 AND r.state='held' AND w.step='submit' AND w.lease_token IS NULL
                 AND NOT EXISTS (SELECT FROM hs_mm.attempts a WHERE a.request_id=r.request_id)""",
            [pk, req],
        )
        if cur.rowcount != 1 or billing.release(req, "internal_fault") != "released":
            raise RuntimeError("Not an unsubmitted fault slot")
        cur.execute(
            """INSERT INTO hs_mm.audit_events(source,event,object_type,object_id)
            VALUES('canary','confirmed_pre_dispatch_failure','request',%s)""",
            [str(req)],
        )


def _log(action, exc=None):
    import traceback

    out = {"canary": action}
    if exc:
        out.update(
            type=type(exc).__name__,
            sqlstate=getattr(exc.__cause__, "sqlstate", None),
            frames=[
                (Path(f.filename).name, f.name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
                if "site-packages" not in f.filename
            ][-6:],
        )
    print(json.dumps(out), flush=True)


def cycle(config):
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    from applications.hidata_backend.hidata_common_backend.src.service.assets_service import AssetService
    from . import provider
    from .entry import pilot
    from ..gateway import worker, billing

    with pilot():
        with connection.cursor() as cur:
            cur.execute(
                """SELECT w.task_id,r.request_id,s.slot,s.route_id,w.step
                       FROM hs_mm.task_control w JOIN hs_mm.reservations r USING(task_id)
                       JOIN hs_mm.requests q ON q.id=r.request_id JOIN hs_mm.canary_slots s USING(capability_id)
                       WHERE r.state='held' AND q.user_id=%s AND q.application_id=%s AND q.key_id=%s
                         AND s.user_id=q.user_id AND s.application_id=q.application_id AND s.key_id=q.key_id
                         AND (w.next_run_at<=clock_timestamp() OR w.lease_until<=clock_timestamp())
                       ORDER BY coalesce(w.next_run_at,w.lease_until),w.task_id LIMIT 1""",
                [config["user"], config["app"], config["key"]],
            )
            row = cur.fetchone()
        if not row:
            return False
        pk, req, slot, route, step = row
        if slot == "fault":
            _failed_before_send(pk, req)
            _log("fault_released")
            return True
        if slot not in {"image", "audio"}:
            raise RuntimeError("Invalid slot")
        claim = worker.claim(pk, route, ttl_seconds=240)
        if not claim:
            return False
        if claim.work == "reconcile":
            worker.pause_for_review(claim, "submission_unknown")
            _log("review")
            return True
    task = GenerateTask.objects.get(pk=pk, user_id=config["user"])
    quote = provider.restore(task)
    if quote.family != slot or claim.request_id != req:
        raise RuntimeError("Slot mismatch")
    if claim.work == "submit":
        try:
            job = provider.submit(task, quote)
        except Exception as exc:
            _log("upstream_uncertain", exc)
            with pilot():
                worker.record_outcome(claim, state="unknown", error="submit_uncertain")
            return True
        with pilot():
            worker.record_outcome(claim, state="accepted", upstream_id=job, retry_after=2)
        _log("submitted_" + slot)
        return True
    if claim.work not in {"poll", "store"} or not claim.upstream_id:
        raise RuntimeError("Unbound attempt")
    try:
        result = provider.poll(task, quote, claim.upstream_id)
    except provider.TerminalFailure:
        with pilot():
            if claim.work == "store":
                worker.pause_for_review(claim, "conflicting_outcome")
            else:
                worker.record_outcome(claim, state="failed", error="upstream_failed", release=billing.release)
        _log("terminal_" + slot)
        return True
    except Exception as exc:
        _log("poll_error", exc)
        with pilot(), transaction.atomic(), connection.cursor() as cur:
            worker._lock(cur, claim)
            worker._finish(cur, claim, claim.work, 5, "poll_error")
        return True
    with pilot():
        if result is None:
            if claim.work == "store":
                worker.pause_for_review(claim, "conflicting_progress")
            else:
                worker.record_outcome(claim, state="accepted", retry_after=3)
            return True
        if claim.work == "poll":
            worker.record_outcome(claim, state="succeeded")
            claim = worker.claim(pk, ttl_seconds=240)
            if claim is None or claim.work != "store":
                return True
        try:
            obj, items, kwargs = provider.stage(claim, result)
            with transaction.atomic():
                worker.deliver(claim, outputs=[obj], settle=partial(billing.settle, items=items, **kwargs))
                if (
                    len(AssetService.create_task_assets(GenerateTask.objects.get(pk=pk, status="success")))
                    != 1
                ):
                    raise RuntimeError("Expected one asset")
            _log("settled_" + slot)
        except Exception as exc:
            _log("storage_or_settlement", exc)
            # Already paid upstream. Never re-submit or release a successful job.
            with transaction.atomic(), connection.cursor() as cur:
                worker._lock(cur, claim)
                worker._finish(cur, claim, "store", 15, "delivery_error")
    return True


def main():
    from scripts.runtime import load_environment

    cfg = load_environment("backend", docker=True)
    os.environ.clear()
    os.environ.update(cfg, PYTHON_DOTENV_DISABLED="1")
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

    setup_django()
    from django.db import connections
    from .entry import enrollment

    config = enrollment()
    _log("ready")
    while True:
        try:
            busy = cycle(config)
        except Exception as exc:
            _log("cycle_error", exc)
            time.sleep(8)
            busy = False
        finally:
            connections.close_all()
        time.sleep(0.25 if busy else 2)


if __name__ == "__main__":
    main()
