"""Run inside the isolated application image paired with clone.sh. No media or supplier I/O."""

import logging
import os
import sys
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from functools import partial
from unittest import TestCase
from uuid import uuid4

from .. import stages


def check(gt, audio_ms):
    from django.core.exceptions import PermissionDenied
    from django.db import connection, transaction, DatabaseError
    from django.utils.timezone import now
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
        GenerationMapper as old,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        UserPointAccount,
        PointTransaction,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenApplication,
        OpenApiKey,
        OpenApiKeyBudget,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
        GenerationRequest,
    )
    from applications.hidata_backend.hidata_common_backend.src.service import generation_points
    from applications.hidata_backend.hidata_common_backend.src.service.generation_billing_audit import (
        GenerationBillingAuditService,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import Caller
    from ..gateway import billing, media, worker
    from ..procurement.settlement import receipt_args
    from .control import Grant, admit, reverse_undeliverable

    raises = TestCase().assertRaises

    def one(query, *args):
        with connection.cursor() as cur:
            cur.execute(query, args)
            (result,) = cur.fetchall()
            return result

    def switch(login):
        connection.close()
        connection.settings_dict["USER"] = login
        path = "hs_mm_access," if login == "trial_pilot" else ""
        connection.settings_dict["OPTIONS"]["options"] = (
            f"-c search_path=pg_catalog,{path}hidata_common,pg_temp -c statement_timeout=10000 -c lock_timeout=1500"
        )
        assert (
            one("""SELECT current_database(),session_user,current_user,current_setting('listen_addresses'),
                           inet_server_addr(),rolsuper,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=current_user""")
            == ("hsmm_pilot", login, login, "", None, False, False, False)
        )

    from ..compatibility.catalog import inspect_snapshot

    switch("trial_catalog")
    assert one(
        "SELECT has_any_column_privilege(current_user,'hidata_common.user_point_accounts','UPDATE')"
    ) == (False,)
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        result = inspect_snapshot(cur)
        print(
            "catalog",
            result["counts"],
            result["default_acl"],
            result["issues"],
            result["policy_blockers"],
            flush=True,
        )
        assert not result["issues"] and not result["policy_blockers"]
        assert (
            result["counts"]["in_scope"]
            == result["counts"]["passed"]
            == result["default_acl"]["serialized_items"]
        )
        transaction.set_rollback(True)
    switch("trial_legacy")
    assert hasattr(old, "LEGACY")
    with connection.cursor() as cur:
        cur.execute(
            """
        SELECT g.public_model,t.task_type,g.snapshot->>'model_version',t.quoted_point,t.cost_point,
            t.pricing_snapshot#>>'{quote_result,provider_cost_cny}', b.cost_cny,f.file_size,f.mime_type,t.id
        FROM open_generations g JOIN generate_tasks t ON t.id=g.task_id
        JOIN users u ON u.id=t.user_id JOIN provider_balance_calls b ON b.task_id=t.task_id
        JOIN generate_task_outputs o ON o.generation_task_pk=t.id JOIN files f ON f.id=o.file_id
        WHERE g.key_id=(SELECT s.key_id FROM open_generations s JOIN generate_tasks x ON x.id=s.task_id
            WHERE x.task_id=%s) AND u.account LIKE 'hsverify\\_mm\\_%%' AND u.status=2
            AND t.status='success' AND b.status='success' AND b.billable AND b.cost_source='settled'
            AND b.provider_request_id=t.provider_task_id AND NOT b.manual_override
            AND b.cost_cny=(t.pricing_snapshot#>>'{settlement_result,provider_cost_cny}')::numeric
            AND t.task_type IN ('text_to_image','text_to_audio')
        ORDER BY t.task_type""",
            [gt],
        )
        refs = cur.fetchall()
    assert len(refs) == 2 and {r[1] for r in refs} == {"text_to_image", "text_to_audio"}
    assert all(old.get_dispatch_state(r[-1]) for r in refs)
    with transaction.atomic():
        user = User.objects.create(account="trial-pilot", password_hash="!")
        admin = User.objects.create(account="lab-admin", password_hash="!", role="admin")
        UserPointAccount.objects.create(user=user, balance=500)
        PointTransaction.objects.create(
            user=user,
            transaction_no="local-test-only",
            transaction_type="admin_adjust",
            change_amount=500,
            balance_after=500,
        )
        app = OpenApplication.objects.create(owner=user, name="isolated")
        budget = OpenApiKeyBudget.objects.create(application=app, spend_limit_cny=5)
        key = OpenApiKey.objects.create(
            application=app,
            budget=budget,
            name="isolated",
            digest=uuid4().hex + uuid4().hex,
            prefix="isolated",
        )
        caller = Caller(user.pk, app.pk, key.pk)
    switch("trial_pilot")
    assert one("SELECT count(*) FROM hs_mm.requests") == (0,)
    assert audio_ms in range(1, 3600000)
    for query in (
        "SELECT encrypted_key FROM hidata_common.open_media_connections LIMIT 0",
        "SELECT password_hash FROM hidata_common.users LIMIT 0",
        "SET ROLE rehearsal_owner",
    ):
        with raises(DatabaseError) as result:
            one(query)
        assert result.exception.__cause__.sqlstate == "42501"

    def balance():
        return one("SELECT balance,frozen_balance FROM user_point_accounts WHERE user_id=%s", user.pk)

    for model, kind, version, cap, paid, bound, cost, size, mime, _ in refs:
        image = kind == "text_to_image"
        family, operation = ("image", "generate") if image else ("audio", "tts")
        assert version == "6"
        assert model == ("doubao-seedream-5-5" if image else "doubao-tts-2.0")
        assert cap == (44 if image else 2)
        assert size > 0 and 0 < paid <= cap and cost > 0
        grant = Grant(user.pk, app.pk, key.pk, model, int(version), operation, "verify_single_v1", cap)
        params = (
            {"mode": "text-to-image", "size": "16:9", "count": 1, "resolution": "2k", "output_format": "jpeg"}
            if image
            else {"voice": "zh_female_vv_uranus_bigtts"}
        )
        body = GenerationRequest(model=model, prompt="isolated replay", parameters=params, max_points=cap)
        bounds = (billing.Item("in", "prompt", "text"), billing.Item("out", "result", family))
        measured = (
            bounds[0],
            replace(bounds[1], width_px=2688, height_px=1512)
            if image
            else replace(bounds[1], duration_ms=audio_ms, sample_rate_hz=24000),
        )
        submit = partial(
            admit, caller=caller, body=body, bounds=bounds, client_ip="192.0.2.10", cost_bound=Decimal(bound)
        )
        with raises(PermissionDenied):
            submit(replace(grant, key_id=uuid4()), token="other")
        with raises(PermissionDenied):
            submit(replace(grant, version=7), token="drift")
        before, frozen = balance()
        assert frozen == 0
        for scenario in ("cancel", "lost", "success", "reverse"):
            tag = family + "-" + scenario
            order = submit(grant, token=tag)
            assert order.created and order.quoted_points == cap
            assert replace(order, created=False) == submit(grant, token=tag)
            pk = order.task_id
            gt_num = order.task_number
            assert balance() == (before - cap, cap)
            switch("trial_legacy")
            future = now() + timedelta(days=1)
            assert old.get_dispatch_state(pk).manual_review
            assert pk not in old.list_dispatch_recovery_task_ids(future, 100)
            assert not old.claim_task_for_execution(pk, future)
            with transaction.atomic():
                assert not old.mark_task_cancelled(user.pk, pk)
                assert not old.mark_task_failed(pk, "x", "x")
                task = GenerateTask.objects.get(pk=pk)
                with raises(RuntimeError):
                    generation_points.refund_points(task, "invalid")
                with raises(RuntimeError):
                    generation_points.settle_points(task, cap)
            switch("trial_pilot")
            if scenario == "cancel":
                assert worker.cancel_pending(caller, gt_num)
                assert not worker.cancel_pending(caller, gt_num) and not worker.claim(pk)
                assert balance() == (before, 0)
                continue
            claim = worker.claim(pk)
            assert claim.work == "submit" and not worker.claim(pk)
            switch("trial_legacy")
            assert pk not in old.list_provider_recovery_task_ids(future, 100)
            assert not old.claim_task_for_execution(pk, future)
            switch("trial_pilot")
            job = "replay-" + tag
            if scenario == "lost":
                worker.record_outcome(claim, state="unknown", error="timeout")
                with raises(DatabaseError):
                    billing.release(order.request_id, "unconfirmed")
                assert balance() == (before - cap, cap)
                second = worker.claim(pk)
                assert second.work == "reconcile" and second.submit_key == claim.submit_key
                with raises(worker.StaleClaim):
                    worker.record_outcome(claim, state="succeeded", upstream_id=job)
                worker.record_outcome(
                    second, state="failed", upstream_id=job, error="failed", release=billing.release
                )
                assert billing.release(order.request_id, "failed") == "released" and not worker.claim(pk)
                assert balance() == (before, 0)
                continue
            worker.record_outcome(claim, state="accepted", upstream_id=job)
            poll = worker.claim(pk)
            notice = worker.Notice(poll.channel_id, job, "final")
            cb = partial(worker.receive_callback, notice, event_type="succeeded", verified_body=b"replay")
            assert cb() and not cb()
            worker.record_outcome(poll, state="succeeded", notice=notice)
            store = worker.claim(pk)
            obj = worker.prepare_output(store, role="result", mime=mime, size=size)
            settle = partial(
                billing.settle,
                items=measured,
                **receipt_args(reference=job, amount_cny=cost, source="settled"),
            )
            with raises(ValueError):
                worker.deliver(store, outputs=[], settle=settle)
            assert balance() == (before - cap, cap)
            assert worker.deliver(store, outputs=[obj], settle=settle) == paid
            assert settle(order.request_id) == paid and not worker.claim(pk)
            assert balance() == (before - paid, 0)
            switch("trial_legacy")
            assert old.delete_task_outputs(pk, user.pk) == 0
            switch("trial_pilot")
            if scenario == "reverse":
                with raises(PermissionDenied):
                    reverse_undeliverable(order.request_id, actor_id=user.pk)
                assert reverse_undeliverable(order.request_id, actor_id=admin.pk)
                assert not reverse_undeliverable(order.request_id, actor_id=admin.pk)
                with raises(PermissionDenied):
                    media.authorized_file(
                        obj.file_id, user_id=user.pk, application_id=app.pk, key_id=key.pk, model=model
                    )
            else:
                before -= paid
            assert balance() == (before, 0)
        print(
            "PASS", family, "quote", cap, "actual", paid, "cancel / timeout / success / reversal", flush=True
        )
    assert one("SELECT count(*),sum(net_points) FROM hs_mm.request_report") == (8, sum(r[4] for r in refs))
    assert one("SELECT count(*) FROM hs_mm.task_control WHERE step<>'done'") == (0,)
    assert one("SELECT count(*) FROM hs_mm.audit_events WHERE event='delivery_reversed'") == (2,)
    assert one("SELECT count(*) FROM hs_mm.attempts") == (6,)
    assert one("SELECT count(*) FROM hs_mm.reservation_events") == (18,)
    assert balance() == (500 - sum(r[4] for r in refs), 0)
    switch("trial_legacy")
    audit = GenerationBillingAuditService.audit_user(user.pk)
    assert not audit["issues"] and audit["checked_task_count"] == 8
    from applications.hidata_backend.hidata_common_backend.src.service import hispeed_reconciliation as daily
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
    from zoneinfo import ZoneInfo

    report = daily._Report(now().astimezone(ZoneInfo("Asia/Shanghai")).date(), "Asia/Shanghai", 15, 0)
    for row in OpenGeneration.objects.filter(
        application=app, task__error_code="DELIVERY_REVERSED"
    ).select_related("task"):
        row.version = row.snapshot["model_version"]
        entries = list(
            PointTransaction.objects.filter(user=user, related_type="generate_task", related_id=row.task_id)
        )
        daily._task(report, row, entries, [])
        # Split on the accounting boundary in memory only. Never backdate the actual ledger.
        capture_day = report.start.date()
        (refund,) = [e for e in entries if e.transaction_type == "task_refund"]
        refund.created_at += timedelta(days=1)
        before_day = daily._Report(capture_day, "Asia/Shanghai", 15, 0)
        after_day = daily._Report(capture_day + timedelta(days=1), "Asia/Shanghai", 15, 0)
        for target in (before_day, after_day):
            daily._task(target, row, entries, [])
            assert not target.errors
        assert before_day.totals["receipted_cost_cny_day"] > 0
        assert after_day.totals["receipted_cost_cny_day"] == 0
        assert before_day.totals["charged_points_day"] == refund.change_amount
        assert after_day.totals["charged_points_day"] == -refund.change_amount
    assert not report.errors
    assert report.totals["reversed_delivery_points_day"] == sum(r[4] for r in refs)
    assert report.totals["charged_points_day"] == report.totals["customer_charge_cny_day"] == 0
    assert report.totals["receipted_cost_cny_day"] == sum(r[6] for r in refs)
    print(
        "PASS 3 service logins + catalog, legacy fencing, replay, recovery, reversal audit, denied reads and file revocation"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    logging.disable(logging.CRITICAL)
    stages.DB, stages.OWNER, stages.PORT = "hsmm_pilot", "trial_legacy", "5432"
    stages.configure("/run/hsmm")
    os.environ["HISPEED_MEDIA_PILOT_UIDS"] = "all"
    try:
        check(sys.argv[1], int(sys.argv[2]))
    except Exception as exc:
        import traceback

        frames = traceback.extract_tb(exc.__traceback__)
        print(
            type(exc).__name__,
            getattr(exc.__cause__, "sqlstate", ""),
            [(frame.name, frame.lineno) for frame in frames if "/app/.venv" not in frame.filename][-10:],
        )
        if getattr(exc.__cause__, "sqlstate", "") == "42501":
            print(exc.__cause__.diag.message_primary[:100])
        raise SystemExit(1)
