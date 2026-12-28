"""Match one collection to its ledger entry; an order is not a payment identity."""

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
    for payment in payments:
        rows = [
            t for t in own if (t.metadata or {}).get("payment_no") == payment.payment_no
        ]
        if not rows and len(successes) == 1 and payment.id == successes[0].id:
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


def credited_for_payment(order, payment, grant, transactions):
    credited = grant.change_amount if grant else 0
    legacy_schedule = bool(
        grant
        and (order.metadata or {}).get("benefit_schedule")
        and not (grant.metadata or {}).get("benefit_schedule")
    )
    for entry in transactions:
        if (
            entry.user_id != order.user_id
            or entry.related_type != "order"
            or entry.related_id != order.id
            or not entry.transaction_type.startswith("membership_")
        ):
            continue
        number = (entry.metadata or {}).get("payment_no")
        if number == payment.payment_no or (number is None and legacy_schedule):
            credited += entry.change_amount
    return credited
