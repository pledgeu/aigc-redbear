# ruff: noqa: E402
from types import SimpleNamespace as Row

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.model import (
    users_model,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Payment,
)
from applications.hidata_backend.hidata_common_backend.src.service.payment_credit import (
    credited_for_payment,
    matching_grants,
    with_payment_credit,
)


def test_legacy_grant_is_not_assigned_to_multiple_successful_payments():
    order = Row(id=2, user_id=7)
    payments = [
        Row(id=1, payment_no="P1", status="success"),
        Row(id=2, payment_no="P2", status="success"),
    ]
    grant = Row(
        user_id=7,
        related_type="order",
        related_id=2,
        transaction_type="order_grant",
        metadata={},
    )
    assert matching_grants(order, payments, [grant]) == {}
    grant.metadata = {"payment_no": "P2"}
    assert matching_grants(order, payments, [grant]) == {"P2": grant}
    grant.related_id = 99
    assert matching_grants(order, payments, [grant]) == {}


def test_credited_points_exclude_other_payments_and_orders():
    order = Row(id=2, user_id=7, metadata={})
    payment = Row(payment_no="P1")

    def entry(number="P1", order_id=2):
        return Row(
            user_id=7,
            related_type="order",
            related_id=order_id,
            transaction_type="membership_grant",
            metadata={"payment_no": number},
            change_amount=10,
        )

    assert (
        credited_for_payment(
            order, payment, None, [entry(), entry("P2"), entry(order_id=99)]
        )
        == 10
    )


def test_credit_predicate_compiles_to_correlated_payment_and_order_without_database():
    sql, params = (
        with_payment_credit(Payment.objects.all())
        .filter(has_payment_credit=False)
        .query.sql_with_params()
    )
    assert "EXISTS" in sql and "payment_no" in str(params)
    assert "order_grant" in params


def test_renewal_first_period_is_separate_from_cumulative_credit():
    from applications.hidata_backend.hidata_common_backend.src.service.payment_credit import first_credit

    schedule = {"starts_at": "2026-01-01T00:00:00+00:00", "total_points": 300}
    order = Row(id=42, user_id=7, metadata={"benefit_schedule": schedule})
    payment = Row(id=1, payment_no="P1", metadata={}, status="success")
    second = Row(id=2, payment_no="P2", metadata={}, status="success")

    def entry(kind, amount, **metadata):
        return Row(
            related_id=42, related_type="order", user_id=7, transaction_type=kind,
            change_amount=amount, metadata=metadata,
        )

    marker = entry("order_grant", 0, payment_no="P1", scheduled=True)
    first = entry("membership_01", 100)
    later = entry("membership_02", 100)
    rows = [marker, later]
    assert first_credit(order, payment, [payment], rows) == (0, schedule)
    rows.append(first)
    assert first_credit(order, payment, [payment], rows) == (100, schedule)
    assert credited_for_payment(order, payment, marker, rows, single_success=True) == 200
    # No untagged benefits can be attributed to either of two payments.
    assert first_credit(order, payment, [payment, second], rows)[0] == 0
    rows.append(entry("membership_01", 100, payment_no="P1"))
    assert first_credit(order, payment, [payment, second], rows)[0] == 100
    assert first_credit(order, second, [payment, second], rows)[0] == 0
    assert credited_for_payment(order, payment, marker, rows, single_success=True) == 200
    # An immediate first grant and another copy of period 01 count once.
    marker.change_amount = 100
    assert credited_for_payment(order, payment, marker, rows, single_success=True) == 200
