"""Imported by the private-cluster verify_hispeed_billing_postgres.py runner."""
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.db import connection, transaction, DatabaseError
from django.utils import timezone


def run(wallet, task, freeze, settle, refund, balances, results):
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTaskOutput
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenApplication, OpenApiKey, OpenApiKeyBudget, OpenGeneration,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.hispeed_reconciliation import reconcile

    if not connection.settings_dict["HOST"].startswith("/tmp/hidata-billing-"):
        raise RuntimeError("Disposable billing cluster required")
    sql = (Path(__file__).resolve().parents[4] / "database/upgrades/20261213_hispeed_shadow_ledger.sql").read_text()
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    journal = "hidata_common.hispeed_shadow_postings"
    with connection.schema_editor() as editor:
        for model in (File, GenerateTaskOutput, OpenApplication, OpenApiKeyBudget, OpenApiKey, OpenGeneration):
            editor.create_model(model)
    assert reconcile(today)["shadow"] == "not_installed"

    # Existing balances must remain untouched and get no fictitious historical postings.
    account = wallet(100)
    grant = PointTransaction.objects.create(
        user_id=account.user_id, transaction_no="bonus-lot", transaction_type="point_recharge",
        change_amount=60, balance_after=100,
        metadata={"package_base_points": 50, "package_bonus_points": 10, "lot_remaining": 60,
                  "lot_expires_at": (timezone.now() + timedelta(days=5)).isoformat(),
                  "raw": "private-payer-must-not-be-copied"},
    )
    with connection.cursor() as cursor:
        cursor.execute("UPDATE public.hispeed_schema_version SET version=2")
        try:
            cursor.execute(sql)
        except DatabaseError as exc:
            cursor.execute("ROLLBACK")
            assert "Expected standalone" in str(exc)
        else:
            raise AssertionError("Wrong database marker accepted")
        cursor.execute("UPDATE public.hispeed_schema_version SET version=1")
        cursor.execute(sql)
        cursor.execute(sql)
        cursor.execute(f"SELECT COUNT(*) FROM {journal}")
        assert cursor.fetchone() == (0,)
    results.append("shadow upgrade refuses other versions, reruns and preserves historical balances")

    app = OpenApplication.objects.create(owner_id=account.user_id, name="shadow")
    item = task(account, 80)
    other = task(account, 10)
    with transaction.atomic():
        freeze(item)
        freeze(other)
    assert balances(account) == (10, 90)
    OpenGeneration.objects.create(application=app, task=item, public_model="offline", source="api",
                                  idempotency_digest="a" * 64, request_hash="b" * 64)
    before = reconcile(today)
    assert before["shadow"] == "observed" and before["issue_counts"] == {}, before
    assert before["totals"]["reserved_points_current"] == 80
    assert before["totals"]["package_bonus_issued_day"] == 10
    try:
        with transaction.atomic():
            settle(item, 40)
            raise RuntimeError("rollback test")
    except RuntimeError as exc:
        assert str(exc) == "rollback test"
    assert balances(account) == (10, 90)
    assert reconcile(today)["totals"] == before["totals"]
    results.append("shadow and mixed-batch movements roll back with their source transaction")

    # Exercise the real point mutations. Other verification cases cover the
    # enclosing task lifecycle; the report here intentionally catches that gap.
    assert settle(item, 40) == settle(item, 40) == 40
    refund(other)
    refund(other)
    assert balances(account) == (60, 0)
    grant.refresh_from_db()
    assert grant.metadata["lot_remaining"] == 20
    adjustment = PointTransaction.objects.get(related_id=item.pk, transaction_type="task_adjustment")
    assert adjustment.metadata["point_returns"][0]["points"] == 20
    assert adjustment.metadata["untagged_returns"][0]["points"] == 20
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT facts FROM {journal} WHERE stream='ledger' AND source_id=%s ORDER BY id", [
            adjustment.metadata["reservation_id"]])
        states = [str(row[0]) for row in cursor.fetchall()]
        assert len(states) == 2 and "frozen" in states[0] and "settled" in states[1]
        cursor.execute(f"SELECT COUNT(*) FROM {journal} WHERE facts::text LIKE '%%private-payer%%'")
        assert cursor.fetchone() == (0,)
        cursor.execute(f"SELECT COUNT(*) FROM {journal} WHERE facts ? 'reservation_id'")
        assert cursor.fetchone() == (2,)
        for mutation in (f"DELETE FROM {journal}", f"UPDATE {journal} SET user_id=42", f"TRUNCATE {journal}",
                         f"INSERT INTO {journal} DEFAULT VALUES"):
            try:
                with transaction.atomic():
                    cursor.execute(mutation)
            except DatabaseError as exc:
                assert "append-only" in str(exc)
            else:
                raise AssertionError("Shadow mutation succeeded")
    results.append("append-only journal retains freeze, settlement, allocation, charge and refund links once")
    report = reconcile(today)
    assert "shadow_wallet_gap" not in report["issue_counts"], report
    assert report["issue_counts"]["wallet_hold_conflict"] == 1
    with transaction.atomic():
        account.balance += 1
        account.save(update_fields=["balance"])
    assert reconcile(today)["issue_counts"]["shadow_wallet_gap"] == 1
    results.append("shadow comparison detects an unmatched wallet mutation without modifying it")
