"""Exercise real wallet locks in a disposable PostgreSQL cluster, never an app DB.

Run from the repository root with .dev/venv/bin/python and local pg_config tools.
Only membership entitlement syncing is substituted; balance, ledger and task
mutations use the production service/mapper and real database transactions.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[4]


def check_wallet_migration(connection, wallet):
    from django.db import DatabaseError, IntegrityError

    sql = (ROOT / "database/upgrades/20261213_hispeed_wallet_guard.sql").read_text()
    account = wallet(25)

    def expect_refusal(reason):
        with connection.cursor() as cursor:
            try:
                cursor.execute(sql)
            except DatabaseError as exc:
                cursor.execute("ROLLBACK")
                assert reason in str(exc), str(exc)
            else:
                raise AssertionError("Unexpectedly accepted wallet migration")

    table = "hidata_common.user_point_accounts"
    name = "ck_hispeed_wallet_nonnegative"
    with connection.cursor() as cursor:
        for field in ("balance", "frozen_balance"):
            try:
                cursor.execute(f"UPDATE {table} SET {field} = -1 WHERE id=%s", [account.pk])
            except IntegrityError as exc:
                assert name in str(exc)
            else:
                raise AssertionError(f"ORM schema allows negative {field}")

        # Simulate the old schema in this private, disposable cluster only.
        cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        expect_refusal("Standalone HiSpeed schema marker required")
        cursor.execute("CREATE TABLE public.hispeed_schema_version (version integer PRIMARY KEY)")
        cursor.execute("INSERT INTO public.hispeed_schema_version VALUES (2)")
        expect_refusal("Expected standalone HiSpeed schema v1")
        cursor.execute("UPDATE public.hispeed_schema_version SET version=1")
        cursor.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK (balance >= 0)")
        expect_refusal("Conflicting wallet constraint")
        cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        cursor.execute(f"UPDATE {table} SET balance=-1 WHERE id=%s", [account.pk])
        expect_refusal(name)
        account.refresh_from_db()
        assert account.balance == -1
        cursor.execute(f"UPDATE {table} SET balance=25 WHERE id=%s", [account.pk])
        cursor.execute(sql)
        cursor.execute(sql)
        cursor.execute("SELECT convalidated FROM pg_constraint WHERE conrelid=%s::regclass AND conname=%s",
                       [table, name])
        assert cursor.fetchall() == [(True,)]
    account.refresh_from_db()
    assert (account.balance, account.frozen_balance) == (25, 0)


def check(socket_path):
    import django
    from django.conf import settings

    settings.configure(
        INSTALLED_APPS=["django.contrib.contenttypes"], USE_TZ=True,
        DATABASES={"default": {
            "ENGINE": "django.db.backends.postgresql", "NAME": "postgres",
            "USER": "billing_test", "HOST": socket_path, "PORT": "55441",
            "OPTIONS": {"options": "-c statement_timeout=15000 -c lock_timeout=10000 "
                                   "-c search_path=hidata_common,hidata_ai,public"},
        }},
    )
    django.setup()
    from django.db import connection, connections, transaction
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        UserPointAccount, PointTransaction, Order, Payment, Plan,
    )
    from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import BillingMapper
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    from applications.hidata_backend.hidata_common_backend.src.service.generation_billing_audit import GenerationBillingAuditService
    from applications.hidata_backend.hidata_common_backend.src.service.payment_service import PaymentService
    from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import PaymentSuccessNotificationSchema
    from applications.hidata_backend.hidata_common_backend.src.service import membership_points_service
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

    with connection.cursor() as cursor:
        cursor.execute("CREATE SCHEMA hidata_common")
    with connection.schema_editor() as editor:
        for model in (User, AiProvider, AiModel, GenerateTask, UserPointAccount, PointTransaction, Plan, Order, Payment):
            editor.create_model(model)

    def race(actions):
        gate = Barrier(len(actions))

        def contender(action):
            try:
                gate.wait(timeout=10)
                return action()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            futures = [pool.submit(contender, action) for action in actions]
            return [future.result(timeout=30) for future in futures]

    def wallet(balance=100):
        user = User.objects.create(account="billing-" + uuid4().hex)
        return UserPointAccount.objects.create(user=user, balance=balance)

    def task(account, points=10):
        return GenerateTask.objects.create(
            user_id=account.user_id, task_id="GT" + uuid4().hex,
            task_type="text_to_image", quoted_point=points,
        )

    def balances(account):
        account.refresh_from_db()
        return account.balance, account.frozen_balance

    def freeze(item):
        with transaction.atomic():
            GenerateService._freeze_points(item)

    def settle(item, points):
        with transaction.atomic():
            return GenerateService._settle_points(item, points)

    def refund(item):
        with transaction.atomic():
            GenerateService._refund_points(item, "isolated billing verification")

    results = []
    check_wallet_migration(connection, wallet)
    results.append("wallet constraints, marker and version guards, dirty data rollback, re-entrant upgrade")
    from applications.hidata_backend.hidata_common_backend.tests import check_shadow_ledger
    check_shadow_ledger.run(wallet, task, freeze, settle, refund, balances, results)

    def checkout(account, order=None, channel="alipay"):
        if order is None:
            order = Order.objects.create(
                user_id=account.user_id, order_no="OD" + uuid4().hex, order_type="point_recharge",
                subject="offline test", grant_points=40, amount=Decimal("1.23"),
            )
        payment = Payment.objects.create(
            order=order, user_id=account.user_id, channel=channel, amount=order.amount,
            payment_no="PY" + uuid4().hex[:30],
        )
        notification = PaymentSuccessNotificationSchema(
            channel=channel, payment_no=payment.payment_no, amount=order.amount,
            third_party_trade_no="trade-" + uuid4().hex, paid_at=timezone.now(),
        )
        return order, notification

    account = wallet(5)
    order, notice = checkout(account)
    responses = race([lambda: PaymentService.settle_payment_success(notice)] * 8)
    assert all(response.status == "success" for response in responses)
    assert balances(account) == (45, 0)
    assert PointTransaction.objects.get(user_id=account.user_id).metadata["payment_no"] == notice.payment_no
    results.append("8 concurrent verified payment notifications credit one order once")

    account = wallet(5)
    order = Order.objects.create(
        user_id=account.user_id, order_no="OD" + uuid4().hex, order_type="point_recharge",
        subject="checkout race", grant_points=100, amount=Decimal("1.00"),
        expired_at=timezone.now() + timedelta(minutes=30),
    )

    def initiate(channel):
        try:
            return PaymentService._create_or_get_payment(account.user_id, order.pk, channel).payment_no
        except BusinessException as exc:
            assert exc.status_code == 409
            return "conflict"

    attempts = race([lambda: initiate("alipay"), lambda: initiate("wechat_pay")] * 4)
    active = Payment.objects.get(order=order)
    assert attempts.count("conflict") == attempts.count(active.payment_no) == 4
    other = "alipay" if active.channel == "wechat_pay" else "wechat_pay"
    from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import PaymentProviderQueryResponseSchema
    PaymentService._record_gateway_query_result(active.payment_no, PaymentProviderQueryResponseSchema(
        channel=active.channel, payment_no=active.payment_no, status="closed",
    ))
    retry = initiate(other)
    assert retry not in {"conflict", active.payment_no} and initiate(other) == retry
    assert Payment.objects.filter(order=order).count() == 2
    results.append("8 concurrent payment attempts issue one checkout, channel switch after closure")

    def collect(notice):
        try:
            return PaymentService.settle_payment_success(notice).status
        except BusinessException as exc:
            assert exc.status_code == 409
            return "conflict"

    for same_order in (False, True):
        account = wallet(5)
        order, first = checkout(account)
        if same_order:
            _, second = checkout(account, order, "wechat_pay")
        else:
            _, second = checkout(account)
            second.third_party_trade_no = first.third_party_trade_no
        outcomes = race([lambda: collect(first), lambda: collect(second)])
        assert sorted(outcomes) == ["conflict", "success"]
        assert balances(account) == (45, 0)
        assert PointTransaction.objects.filter(user_id=account.user_id).count() == 1
        assert Payment.objects.filter(user_id=account.user_id, status="success").count() == 1
    results.append("concurrent channels on one order and one trade on two orders each credit once")

    account = wallet(5)
    order, notice = checkout(account)
    with patch.object(Payment, "save", side_effect=RuntimeError("injected payment write failure")):
        try:
            PaymentService.settle_payment_success(notice)
        except RuntimeError as exc:
            assert str(exc) == "injected payment write failure"
        else:
            raise AssertionError("Expected payment write failure")
    order.refresh_from_db()
    assert order.status == Payment.objects.get(order=order).status == "pending"
    assert balances(account) == (5, 0) and not PointTransaction.objects.filter(user_id=account.user_id).exists()
    assert collect(notice) == "success" and balances(account) == (45, 0)
    results.append("late payment failure rolls back grant, retry settles once")

    account = wallet(5)
    PointTransaction.objects.create(
        user_id=account.user_id, transaction_no="LOT" + uuid4().hex,
        transaction_type="point_recharge", change_amount=5, balance_after=5,
        metadata={"lot_remaining": 5, "lot_expires_at": (timezone.now() - timedelta(days=1)).isoformat()},
    )
    report = GenerationBillingAuditService.audit_user(account.user_id)
    assert report["issue_count"] == 0 and report["balance"] == 5
    assert balances(account) == (5, 0)
    assert PointTransaction.objects.filter(user_id=account.user_id).count() == 1
    results.append("read-only wallet audit leaves expired lots and balances unchanged")

    with patch.object(membership_points_service, "sync_account", lambda account: account):
        account = wallet()
        item = task(account)
        race([lambda: freeze(item)] * 8)
        assert balances(account) == (90, 10)
        assert PointTransaction.objects.filter(user_id=account.user_id).count() == 1
        results.append("8 duplicate freezes: one reservation and one ledger entry")

        account = wallet(25)
        items = [task(account) for _ in range(8)]

        def try_freeze(item):
            try:
                freeze(item)
                return True
            except BusinessException as exc:
                assert exc.status_code == 402
                return False

        accepted = race([lambda item=item: try_freeze(item) for item in items])
        assert sum(accepted) == 2
        assert balances(account) == (5, 20)
        assert PointTransaction.objects.filter(user_id=account.user_id).count() == 2
        results.append("8 competing tasks with 25 points: exactly two 10-point reservations")

        # Leave unrelated money frozen so an unsafe duplicate settlement can
        # consume it instead of merely failing for insufficient frozen balance.
        for actual in (10, 6, 0, 15):
            account = wallet()
            item, other = task(account), task(account, 30)
            freeze(item)
            freeze(other)
            charged = race([lambda: settle(item, actual)] * 8)
            expected = min(actual, 10)
            assert charged == [expected] * 8
            assert balances(account) == (70 - expected, 30)
            assert PointTransaction.objects.filter(related_id=item.pk, transaction_type="task_adjustment").count() == int(expected < 10)
            try:
                refund(item)
            except RuntimeError:
                pass
            else:
                raise AssertionError("Settled task incorrectly refunded")
            assert balances(account) == (70 - expected, 30)
        results.append("8 duplicate settlements at exact/partial/zero/over-quote cost: other task funds preserved")

        account = wallet()
        item, other = task(account), task(account, 30)
        freeze(item)
        freeze(other)
        race([lambda: refund(item)] * 8)
        assert balances(account) == (70, 30)
        assert PointTransaction.objects.filter(related_id=item.pk, transaction_type="task_refund").count() == 1
        try:
            settle(item, 10)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Refunded task incorrectly settled")
        assert balances(account) == (70, 30)
        results.append("8 duplicate refunds: one refund; refunded task cannot settle")

        account = wallet()
        lot = PointTransaction.objects.create(
            user_id=account.user_id, transaction_no="LOT" + uuid4().hex,
            transaction_type="point_recharge", change_amount=100, balance_after=100,
            metadata={"lot_remaining": 100, "lot_expires_at": (timezone.now() + timedelta(days=30)).isoformat()},
        )
        item, other = task(account), task(account, 20)
        freeze(item)
        freeze(other)
        lot.refresh_from_db()
        assert lot.metadata["lot_remaining"] == 70
        race([lambda: settle(item, 6)] * 8)
        race([lambda: refund(other)] * 8)
        lot.refresh_from_db()
        assert balances(account) == (94, 0)
        assert lot.metadata["lot_remaining"] == 94
        assert sum(
            entry.change_amount for entry in PointTransaction.objects.filter(user_id=account.user_id)
        ) == 94
        results.append("membership lot provenance: concurrent settlement/refund returns original credits once")

        for _ in range(8):
            account = wallet()
            item, other = task(account), task(account, 30)
            freeze(item)
            freeze(other)

            def transition(operation):
                try:
                    operation()
                    return True
                except RuntimeError:
                    return False

            outcomes = race([lambda: transition(lambda: settle(item, 6)), lambda: transition(lambda: refund(item))])
            assert sum(outcomes) == 1
            assert balances(account) in {(64, 30), (70, 30)}
            assert PointTransaction.objects.filter(related_id=item.pk).count() == 2
        results.append("8 settlement/refund races: exactly one terminal transition")

        for index, operation in enumerate((lambda item: freeze(item), lambda item: settle(item, 6), lambda item: refund(item))):
            account = wallet()
            item = task(account)
            # Only the first operation begins without a reservation.
            if index:
                freeze(item)
            before = balances(account)
            before_count = PointTransaction.objects.filter(user_id=account.user_id).count()
            with patch.object(BillingMapper, "create_point_transaction", side_effect=RuntimeError("injected ledger failure")):
                try:
                    operation(item)
                except RuntimeError as exc:
                    assert str(exc) == "injected ledger failure"
                else:
                    raise AssertionError("Expected injected ledger failure")
            assert balances(account) == before
            assert PointTransaction.objects.filter(user_id=account.user_id).count() == before_count
            results.append("balance/ledger atomic rollback")

        account = wallet()
        item = task(account)
        freeze(item)
        save_entry = PointTransaction.save

        def fail_terminal_save(entry, *args, **kwargs):
            if entry.transaction_type == "task_cost" and entry.metadata.get("status") == "settled":
                raise RuntimeError("injected settlement checkpoint failure")
            return save_entry(entry, *args, **kwargs)

        with patch.object(PointTransaction, "save", fail_terminal_save):
            try:
                settle(item, 10)
            except RuntimeError as exc:
                assert str(exc) == "injected settlement checkpoint failure"
            else:
                raise AssertionError("Expected checkpoint failure")
        assert balances(account) == (90, 10)
        assert PointTransaction.objects.get(related_id=item.pk).metadata["status"] == "frozen"
        assert settle(item, 10) == 10 and balances(account) == (90, 0)
        results.append("settlement metadata failure rolls back funds; recovery settles once")

        # Real row locking decides whether an unsubmitted task is cancelled or
        # claimed. There must never be both a refund and an executable claim.
        for _ in range(8):
            account = wallet()
            item = task(account)
            freeze(item)

            def cancel():
                with transaction.atomic():
                    changed = GenerationMapper.mark_task_cancelled(account.user_id, item.pk)
                    if changed:
                        GenerateService._refund_points(item, "race cancellation")
                    return changed

            def claim():
                return GenerationMapper.claim_task_for_execution(
                    item.pk, timezone.now() - timedelta(minutes=30), claim_started_at=timezone.now()
                )

            cancelled, claimed = race([cancel, claim])
            assert cancelled + claimed == 1
            item.refresh_from_db()
            assert item.status == ("cancelled" if cancelled else "processing")
            assert balances(account) == ((100, 0) if cancelled else (90, 10))
        results.append("8 cancellation/worker claim races: cancellation or execution, never both")

        account = wallet()
        item = task(account)
        freeze(item)
        GenerateTask.objects.filter(pk=item.pk).update(
            provider_task_id="paid-upstream", result_summary={"_provider_job": {"phase": "polling"}}
        )
        with transaction.atomic():
            assert GenerationMapper.mark_task_cancelled(account.user_id, item.pk) == 0
        assert balances(account) == (90, 10)
        results.append("accepted supplier task awaiting polling cannot be cancelled/refunded")

        account = wallet()
        item = task(account)
        freeze(item)
        old = timezone.now() - timedelta(days=1)
        for status in ("pending", "processing"):
            GenerateTask.objects.filter(pk=item.pk).update(
                status=status, updated_at=old, submitted_at=old,
                result_summary={"_provider_job": {"phase": "unknown", "route": {"open_published_route": True},
                    "reconciliation_required": True, "reconciliation_manual_required": True}},
            )
            assert GenerationMapper.claim_task_for_execution(item.pk, timezone.now()) == 0
            assert item.pk not in GenerationMapper.list_dispatch_recovery_task_ids(timezone.now(), 1000)
            assert item.pk not in GenerationMapper.list_provider_recovery_task_ids(timezone.now(), 1000)
        assert balances(account) == (90, 10)
        results.append("manual reconciliation is excluded from PostgreSQL claim and recovery queries")

        from applications.hidata_backend.hidata_common_backend.src.service.open_generation_reads import _ProviderResultIsObject
        for payload, valid in (({}, False), ({"_provider_job": {"result": {}}}, True),
                               ({"_provider_job": {"result": "invalid"}}, False),
                               ({"_provider_job": {"result": None}}, False)):
            GenerateTask.objects.filter(pk=item.pk).update(result_summary=payload)
            query = GenerateTask.objects.filter(pk=item.pk).alias(
                complete_object=_ProviderResultIsObject("result_summary"))
            assert query.filter(complete_object=True).exists() is valid
        results.append("public running-status checkpoint predicate accepts only JSON objects on PostgreSQL")

    connections.close_all()
    for result in results:
        print("PASS:", result)


if __name__ == "__main__":
    offline = runpy.run_path(str(ROOT / "scripts/test.py"))["env"]
    sys.path.insert(0, str(ROOT))
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="hidata-billing-", dir="/tmp") as scratch:
        data = str(Path(scratch) / "data")
        ctl = [str(bindir / "pg_ctl"), "-D", data, "-w"]
        subprocess.run([str(bindir / "initdb"), "-D", data, "-U", "billing_test", "-A", "trust", "--no-locale"],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run([*ctl, "-o", f"-h '' -k {scratch} -p 55441 -F", "-l", str(Path(scratch) / "postgres.log"), "start"],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            with patch.dict(os.environ, offline, clear=True):
                check(scratch)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True, stdout=subprocess.DEVNULL)
