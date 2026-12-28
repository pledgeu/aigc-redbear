"""Order reporting only. Never change callback or recovery eligibility."""

from django.db.models import (
    BigIntegerField, Case, Exists, OuterRef, Q, Subquery, TextField, Value, When,
)
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order, Payment, PointTransaction,
)
from .payment_credit import future_benefit


def pending_receipts(orders, now):
    """Fetch only deferred receipts without a confirmed first credit.

    Check the due date once in Python. SQL never casts historical JSON to a
    timestamp, and the page/count/summary queries reuse the same exception IDs.
    """
    owner = Order.objects.filter(pk=OuterRef("related_id"), user_id=OuterRef("user_id"))
    successes = Payment.objects.filter(
        order_id=OuterRef("related_id"), user_id=OuterRef("user_id"), status="success",
    ).order_by("pk")
    periods = PointTransaction.objects.filter(
        user_id=OuterRef("user_id"), related_type="order", related_id=OuterRef("related_id"),
        transaction_type="membership_01", change_amount__gt=0,
    )
    tagged = periods.alias(
        number=Cast(KeyTextTransform("payment_no", "metadata"), TextField())
    ).filter(number=OuterRef("receipt_no"))
    untagged = periods.exclude(metadata__has_key="payment_no")

    # An order-level schedule is unambiguous with one successful payment or
    # an offline receipt. A payment-specific schedule requires tagged periods.
    single = ~Exists(successes[1:2])
    legacy = single & Exists(owner.filter(metadata__benefit_schedule__isnull=False)) & Q(
        metadata__benefit_schedule__isnull=True
    )
    markers = PointTransaction.objects.filter(
        related_type="order", transaction_type="order_grant", change_amount=0,
        metadata__scheduled=True,
        related_id__in=orders.filter(status="paid", grant_points__gt=0).order_by().values("pk"),
    ).alias(
        receipt_no=Coalesce(
            KeyTextTransform("payment_no", "metadata"),
            Subquery(successes.values("payment_no")[:1]), output_field=TextField(),
        ),
    ).annotate(
        issued=Coalesce(
            Subquery(tagged.values("change_amount")[:1]),
            Case(When(legacy, then=Subquery(untagged.values("change_amount")[:1]))),
            Value(0), output_field=BigIntegerField(),
        )
    ).filter(
        issued__lt=Subquery(owner.values("grant_points")[:1])
    ).annotate(
        payment_plan=Subquery(
            successes.filter(payment_no=OuterRef("receipt_no")).values("metadata__benefit_schedule")[:1]
        ),
        order_plan=Case(When(single, then=Subquery(owner.values("metadata__benefit_schedule")[:1]))),
    ).values_list("pk", "issued", "metadata__benefit_schedule", "payment_plan", "order_plan")
    return [
        pk for pk, issued, receipt, payment, order in markers.iterator(chunk_size=500)
        if issued or not future_benefit(receipt or payment or order, now)
    ]


def _covered(expected, pending):
    return Q(change_amount__gte=expected) | (
        Q(change_amount=0, metadata__scheduled=True) & ~Q(pk__in=pending)
    )


def _missing_payment_credit(successes, pending):
    """Choose the receipt before checking its amount, as matching_grants does.

    Otherwise a legacy untagged credit could mask an overdue payment-specific
    renewal on the same order.
    """
    other_success = Payment.objects.filter(
        user_id=OuterRef("user_id"), order_id=OuterRef("related_id"), status="success",
    ).order_by()[1:2]
    grants = PointTransaction.objects.filter(
        user_id=OuterRef("user_id"), related_type="order", related_id=OuterRef("order_id"),
        transaction_type="order_grant",
    ).alias(
        receipt=Cast(KeyTextTransform("payment_no", "metadata"), TextField()),
        tagged=Q(metadata__has_key="payment_no"),
    ).filter(
        Q(receipt=OuterRef("payment_no")) | (Q(tagged=False) & ~Exists(other_success))
    ).annotate(
        covered=_covered(OuterRef("order__grant_points"), pending)
    ).order_by("-tagged", "pk")
    return successes.exclude(order__grant_points=0).alias(
        credited=Coalesce(Subquery(grants.values("covered")[:1]), Value(False))
    ).filter(credited=False)


def order_credit_scope(orders, payments, now):
    """One definition for payment and finance filters and pending totals."""
    pending = pending_receipts(orders, now)
    successes = payments.filter(order_id=OuterRef("pk"), status="success")
    missing = _missing_payment_credit(successes, pending)
    finance_grants = PointTransaction.objects.alias(
        receipt=Cast(KeyTextTransform("payment_no", "metadata"), TextField())
    ).filter(
        user_id=OuterRef("user_id"), related_type="order", related_id=OuterRef("pk"),
        transaction_type="order_grant", receipt=OuterRef("finance_no"),
    ).filter(_covered(OuterRef("grant_points"), pending))
    scoped = orders.alias(
        has_success=Exists(successes), missing_credit=Exists(missing),
        finance_granted=Exists(finance_grants),
    )
    finance = Q(
        status="paid", has_success=False, metadata__settlement_mode="finance",
        finance_no__isnull=False,
    ) & ~Q(finance_no="")
    paid = (Q(status="paid") | Q(has_success=True)) & ~Q(status="refunded")
    complete = Q(status="paid", has_success=True, missing_credit=False) | (
        finance & (Q(grant_points=0) | Q(finance_granted=True))
    )
    return scoped, finance, paid, complete
