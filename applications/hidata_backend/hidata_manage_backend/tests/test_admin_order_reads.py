"""Exercise real Django joins in an isolated in-memory database only."""
import subprocess
import sys


def test_order_page_and_reconciliation():
    result = subprocess.run(
        [sys.executable, "-c", "import runpy; runpy.run_path(" + repr(__file__) + ", run_name='__main__')"],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == "__main__":
    import django
    from django.conf import settings

    settings.configure(
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        INSTALLED_APPS=[], USE_TZ=True, SECRET_KEY="offline-only",
    )
    django.setup()
    from unittest.mock import patch
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        Order, Payment, Plan, PointTransaction,
    )
    from applications.hidata_backend.hidata_manage_backend.src.service.billing_service import (
        BillingManageService as service,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.payment_service import PaymentService

    with connection.schema_editor() as editor:
        for model in (User, Plan, Order, Payment, PointTransaction):
            editor.create_model(model)
    owner = User.objects.create(account="owner")
    other = User.objects.create(account="other")

    def order(number, status="paid", currency="CNY", **kwargs):
        row = Order.objects.create(
            order_no=number, amount="12.50", user=owner, grant_points=100,
            status=status, currency=currency, **kwargs,
        )
        Payment.objects.create(
            payment_no="P-" + number, channel="alipay", order=row, user=owner, amount=row.amount,
            currency=currency, status="pending" if status == "pending" else "success",
        )
        return row

    def grant(row, user=owner, amount=100, **metadata):
        PointTransaction.objects.create(
            transaction_no="T-" + row.order_no + user.account, transaction_type="order_grant",
            related_type="order", related_id=row.id, user=user, change_amount=amount,
            balance_after=amount, metadata=metadata,
        )

    first = order("first")
    grant(first, payment_no="P-first")
    Payment.objects.create(payment_no="failed-attempt", channel="wechat_pay", status="failed",
                           order=first, amount=first.amount, user=owner)
    grant(order("legacy", currency="USD"))  # sole success without a payment_no on the grant
    missing = order("missing")
    grant(missing, user=other, payment_no="P-missing")
    grant(missing, payment_no="unrelated")
    grant(order("later", metadata={"benefit_schedule": {"starts_at": "2099-01-01T00:00:00+08:00", "total_points": 300}}),
          amount=0, scheduled=True, payment_no="P-later")
    order("refunded", status="refunded")
    order("unpaid", status="pending")
    Order.objects.update(created_at=first.created_at)

    with CaptureQueriesContext(connection) as queries:
        page = service.list_orders(offset=1, limit=2)
    assert len(queries) == 6, queries.captured_queries
    assert [row["order_no"] for row in page["items"]] == ["refunded", "later"]
    assert page["items"][1]["expected_points"] == 300
    assert page["summary"] == dict(orders=6, payments=7, paid_amount="37.50", pending_credit=1), page
    assert page["total"] == 6
    with CaptureQueriesContext(connection) as queries:
        all_rows = service.list_orders()["items"]
    assert len(queries) == 6
    for state, expected in {
        "credited": ["legacy", "first"], "scheduled": ["later"], "pending_credit": ["missing"],
        "refunded": ["refunded"], "awaiting_payment": ["unpaid"],
    }.items():
        filtered = service.list_orders(settlement=state)
        assert [row["order_no"] for row in filtered["items"]] == expected, filtered
        assert filtered["items"] == [r for r in all_rows if r["settlement_status"] == state]
    unpaid_grant = service.list_orders(keyword="missing")["items"][0]
    assert len(unpaid_grant["transactions"]) == 1 and unpaid_grant["credited_points"] == 0
    matches = service.list_orders(channel="wechat_pay", keyword="P-first")
    assert matches["summary"] == dict(orders=1, payments=2, paid_amount="12.50", pending_credit=0)
    assert service.list_orders(offset=100)["items"] == []
    with patch.object(PaymentService, "sync_alipay_payment"):
        assert service.reconcile_payment("P-missing") == dict(settlement_status="pending_credit", credited_points=0)
        assert service.reconcile_payment("P-first") == dict(settlement_status="credited", credited_points=100)

    # The finance endpoint records a confirmed collection with no online attempt.
    finance = Order.objects.create(
        order_no="offline", amount="7.00", user=owner, grant_points=100, status="paid",
        metadata={"settlement_mode": "finance", "finance_reference": "REF-12345"},
    )
    grant(finance, user=other, payment_no="REF-12345")
    assert service.list_orders(keyword="REF-12345", settlement="pending_credit")["total"] == 1
    grant(finance, payment_no="REF-12345")
    result = service.list_orders(keyword="REF-12345", settlement="credited")
    assert result["summary"] == dict(orders=1, payments=0, paid_amount="7.00", pending_credit=0)
    item = result["items"][0]
    assert item["credited_points"] == item["expected_points"] == 100
    assert item["payments"] == [] and item["paid_amount"] == "7.00"

    # Finance receipts use a zero grant followed by an untagged membership_01.
    renewal = Order.objects.create(
        order_no="renewal", amount="12.50", user=owner, grant_points=100, status="paid",
        metadata={
            "settlement_mode": "finance", "finance_reference": "REF-RENEW",
            "benefit_schedule": {"starts_at": "2026-01-01T00:00:00+00:00", "total_points": 300},
        },
    )
    grant(renewal, amount=0, payment_no="REF-RENEW", scheduled=True)
    PointTransaction.objects.create(
        transaction_no="RENEW-01", transaction_type="membership_01", related_type="order",
        related_id=renewal.id, user=owner, change_amount=100, balance_after=100,
    )
    result = service.list_orders(keyword="REF-RENEW", settlement="scheduled")
    assert result["summary"] == dict(orders=1, payments=0, paid_amount="12.50", pending_credit=0)
    assert result["items"][0]["credited_points"] == 100
    assert result["items"][0]["expected_points"] == 300


    # The customer payment page reports the initial credit, the admin reports
    # all issued periods. A later issue cannot substitute for period 01.
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.mapper.points_center_mapper import PointsCenterMapper
    from applications.hidata_backend.hidata_common_backend.src.service.points_center_service import PointsCenterService

    paid = order("renewed-online", metadata={"benefit_schedule": renewal.metadata["benefit_schedule"]})
    grant(paid, amount=0, payment_no="P-renewed-online", scheduled=True)
    with patch.object(PointsCenterMapper, "get_account", return_value=SimpleNamespace(balance=200)):
        for period, state in (("02", "pending_credit"), ("01", "credited")):
            PointTransaction.objects.create(
                transaction_no="ONLINE-" + period, transaction_type="membership_" + period,
                user=owner, related_type="order", related_id=paid.id, change_amount=100, balance_after=200,
            )
            status = PointsCenterService.payment_status(owner.pk, "P-renewed-online")
            assert status["settlement_status"] == state
            assert status["credited_points"] == (100 if period == "01" else 0)
            report_state = "scheduled" if period == "01" else "pending_credit"
            report = service.list_orders(keyword="renewed-online", settlement=report_state)
            assert report["total"] == 1
            assert report["summary"]["pending_credit"] == int(period == "02")
            assert report["items"][0]["settlement_status"] == report_state
            assert report["items"][0]["payments"][0]["settlement_status"] == report_state
    assert service.list_orders(keyword="renewed-online")["items"][0]["credited_points"] == 200
