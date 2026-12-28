"""Match one collection to its ledger entry; an order is not a payment identity."""

from datetime import datetime
from types import SimpleNamespace

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Payment,
    PointTransaction,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def with_payment_credit(queryset):
    """SQL predicate shared by admin, recovery and monitoring; no per-row queries."""
    from django.db.models import BooleanField, Case, Exists, OuterRef, Q, Value, When
    from django.db.models.fields.json import KeyTextTransform

    grants = PointTransaction.objects.filter(
        user_id=OuterRef("user_id"),
        related_type="order",
        related_id=OuterRef("order_id"),
        transaction_type="order_grant",
    ).filter(
        Q(change_amount=OuterRef("order__grant_points")) | Q(metadata__scheduled=True)
    )
    exact = grants.alias(
        grant_payment=KeyTextTransform("payment_no", "metadata")
    ).filter(grant_payment=OuterRef("payment_no"))
    legacy = grants.exclude(metadata__has_key="payment_no")
    others = Payment.objects.filter(
        order_id=OuterRef("order_id"), status="success"
    ).exclude(pk=OuterRef("pk"))
    return queryset.alias(
        has_payment_credit=Case(
            When(~Q(status="success"), then=Value(False)),
            When(order__grant_points=0, then=Value(True)),
            When(Exists(exact), then=Value(True)),
            When(~Exists(others) & Exists(legacy), then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        )
    )


def grant_for_payment(payment):
    grants = PointTransaction.objects.filter(
        user_id=payment.user_id,
        related_type="order",
        related_id=payment.order_id,
        transaction_type="order_grant",
    )
    matched = grants.filter(metadata__payment_no=payment.payment_no).first()
    if matched:
        return matched
    legacy = list(grants.exclude(metadata__has_key="payment_no")[:2])
    if not legacy:
        return None
    # Legacy untagged evidence can only belong to the sole successful payment.
    successes = list(
        Payment.objects.filter(order_id=payment.order_id, status="success").values_list(
            "id", flat=True
        )[:2]
    )
    if len(legacy) == 1 and successes == [payment.id]:
        return legacy[0]
    if payment.id in successes or not successes:
        raise BusinessException(
            message="历史积分流水缺少支付关联，请先核对，不能自动补发", status_code=409
        )
    # Target ledger permits one grant per order. Never mutate old attribution or
    # credit a second successful collection without an explicit reconciliation.
    raise BusinessException(
        message="同一订单多笔收款不能自动补发，请核对支付单与积分流水", status_code=409
    )


def matching_grants(order, payments, transactions):
    """Read-only mapping shared by admin/status, with conservative legacy fallback."""
    own = [
        t
        for t in transactions
        if t.user_id == order.user_id
        and t.related_type == "order"
        and t.related_id == order.id
        and t.transaction_type == "order_grant"
    ]
    successes = [p for p in payments if p.status == "success"]
    result = {}
    for payment in successes:
        rows = [
            t for t in own if (t.metadata or {}).get("payment_no") == payment.payment_no
        ]
        if not rows and len(successes) == 1:
            rows = [t for t in own if "payment_no" not in (t.metadata or {})]
        if len(rows) == 1:
            result[payment.payment_no] = rows[0]
    return result


def grant_is_complete(order, grant):
    return order.grant_points == 0 or bool(
        grant
        and (
            grant.change_amount == order.grant_points
            or (grant.metadata or {}).get("scheduled") is True
        )
    )


def credited_for_payment(
    order, payment, grant, transactions, *, single_success=False, first_only=False
):
    """Count each issue period once, never borrow an unowned payment's credits.

    A positive order_grant already covers period 01. A deferred renewal has
    a zero grant followed by membership_01. Older order-level schedules have
    untagged periods, attributable only to a sole collection or finance receipt.
    """
    if getattr(payment, "status", "success") != "success":
        return 0
    initial = int(grant.change_amount) if grant else 0
    grant_data = (grant.metadata or {}) if grant else {}
    order_data = order.metadata or {}
    legacy_schedule = (
        grant is not None
        and single_success
        and order_data.get("benefit_schedule")
        and not grant_data.get("benefit_schedule")
    )
    if first_only and (initial or grant_data.get("scheduled") is not True):
        return initial

    # Tagged and untagged rows can coexist during a schedule migration. Prefer
    # the exact collection and retain only the first credit for each period.
    periods = {}
    for entry in transactions:
        kind = entry.transaction_type
        if (
            entry.user_id != order.user_id
            or entry.related_type != "order"
            or entry.related_id != order.id
            or not kind.startswith("membership_")
            or (kind != "membership_grant" and not kind.removeprefix("membership_").isdigit())
            or (first_only and kind != "membership_01")
            or (kind == "membership_01" and initial > 0)
            or entry.change_amount <= 0
        ):
            continue
        metadata = entry.metadata or {}
        if metadata.get("payment_no") == payment.payment_no:
            periods[kind] = entry.change_amount
        elif "payment_no" not in metadata and legacy_schedule:
            periods.setdefault(kind, entry.change_amount)
    return initial + sum(periods.values())


def _schedule(order, payment, grant, single_success):
    # A shared legacy schedule cannot establish which collection was renewed.
    return (
        ((grant.metadata or {}).get("benefit_schedule") if grant else None)
        or (payment.metadata or {}).get("benefit_schedule")
        or ((order.metadata or {}).get("benefit_schedule") if single_success else None)
        or {}
    )


def first_credit(order, payment, payments, transactions):
    """A later monthly benefit never proves the initial payment was credited."""
    grant = matching_grants(order, payments, transactions).get(payment.payment_no)
    single_success = sum(p.status == "success" for p in payments) == 1
    credited = credited_for_payment(
        order, payment, grant, transactions, single_success=single_success, first_only=True,
    )
    if grant and grant.change_amount == 0 and (grant.metadata or {}).get("scheduled") is True:
        return credited, _schedule(order, payment, grant, single_success)
    return credited, None


def expected_for_payment(order, payment, grant, *, single_success):
    schedule = _schedule(order, payment, grant, single_success)
    try:
        return int(schedule.get("total_points", order.grant_points))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return order.grant_points


def future_benefit(schedule, now=None):
    """Only an unambiguous, timezone-aware start can defer the first credit."""
    if not isinstance(schedule, dict):
        return False
    try:
        start = datetime.fromisoformat(schedule["starts_at"])
        return timezone.is_aware(start) and start > (now or timezone.now())
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def report_complete(order, payment, grant, transactions, *, single_success, now):
    if order.grant_points == 0:
        return True
    if not grant:
        return False
    credited = credited_for_payment(
        order, payment, grant, transactions, single_success=single_success, first_only=True,
    )
    if credited >= order.grant_points:
        return True
    return (
        credited == 0 and grant.change_amount == 0
        and (grant.metadata or {}).get("scheduled") is True
        and future_benefit(_schedule(order, payment, grant, single_success), now)
    )


def finance_credit(order, transactions, *, now):
    """Read an existing offline receipt only when no online payment succeeded."""
    metadata = order.metadata or {}
    reference = metadata.get("finance_reference")
    if order.status != "paid" or metadata.get("settlement_mode") != "finance" or not reference:
        return None
    grant = next((
        row for row in transactions
        if row.user_id == order.user_id and row.related_type == "order"
        and row.related_id == order.id and row.transaction_type == "order_grant"
        and (row.metadata or {}).get("payment_no") == reference
    ), None)
    receipt = SimpleNamespace(payment_no=reference, metadata={})
    credited = credited_for_payment(
        order, receipt, grant, transactions, single_success=True
    ) if grant else 0
    expected = expected_for_payment(order, receipt, grant, single_success=True)
    complete = report_complete(order, receipt, grant, transactions, single_success=True, now=now)
    return credited, expected, complete
