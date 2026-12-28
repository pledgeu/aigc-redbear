from datetime import timedelta
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from ..model.billing_model import Order, Payment, ReferralCoupon
from ..utils.exception import BusinessException

DISCOUNT = Decimal("5.00")
MINIMUM = Decimal("50.00")


def unsettled_attempts(order_id):
    # Production accepts late notifications. A local timeout alone cannot release a discount.
    closed = Payment.objects.filter(metadata__last_gateway_query__status="closed")
    return Payment.objects.filter(order_id=order_id).exclude(pk__in=closed.values("pk"))


def issue_signup_coupons(user_id, inviter_id):
    expires = timezone.now() + timedelta(days=30)
    ReferralCoupon.objects.bulk_create(
        [
            ReferralCoupon(
                owner_id=owner,
                signup_id=user_id,
                discount=DISCOUNT,
                minimum=MINIMUM,
                expires_at=expires,
            )
            for owner in (user_id, inviter_id)
        ]
    )


def available_coupons(user_id):
    now = timezone.now()
    ended = Q(order__status__in=["expired", "cancelled"]) | Q(
        order__status="pending", order__expired_at__lte=now
    )
    reusable = (
        Q(order__isnull=True)
        | Q(order__status="refunded")
        | (ended & ~Exists(unsettled_attempts(OuterRef("order_id"))))
    )
    return list(
        ReferralCoupon.objects.filter(reusable, owner_id=user_id, expires_at__gt=now)
        .order_by("expires_at", "id")
        .values("id", "discount", "minimum", "expires_at")
    )


def coupon_center(user_id, status: str = "all"):
    """Return the user's coupons grouped by lifecycle state.

    A coupon held by a cancelled/expired order is available again (the same
    reservation rule as :func:`available_coupons`).  A refunded order is also
    reusable, so it is intentionally reported as available rather than used.
    """
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        ReferralCoupon,
    )

    now = timezone.now()
    rows = ReferralCoupon.objects.filter(owner_id=user_id).select_related("order")
    result = []
    for coupon in rows.order_by("expires_at", "id"):
        order = coupon.order
        if coupon.expires_at <= now and not (
            order and order.status == "refunded"
        ):
            state = "expired"
        elif order is None or order.status in {
            "cancelled",
            "expired",
            "refunded",
        }:
            state = "available"
        else:
            state = "used"
        if status != "all" and status != state:
            continue
        result.append(
            {
                "id": coupon.id,
                "discount": str(coupon.discount),
                "minimum": str(coupon.minimum),
                "expires_at": coupon.expires_at,
                "status": state,
                "order_no": order.order_no if order else None,
                "used_at": (
                    order.paid_at or order.created_at
                    if order and state == "used"
                    else None
                ),
            }
        )
    return result


def apply_coupon(order, coupon_id):
    """Called inside order creation. Both reservation and discount roll back on failure."""
    now = timezone.now()
    coupon = (
        ReferralCoupon.objects.select_for_update()
        .filter(pk=coupon_id, owner_id=order.user_id)
        .first()
    )
    if not coupon or coupon.expires_at <= now:
        raise BusinessException("优惠券不存在或已过期", 422)
    if coupon.order_id:
        prior = Order.objects.select_for_update().get(pk=coupon.order_id)
        if prior.status == "pending" and prior.expired_at and prior.expired_at <= now:
            prior.status = "expired"
            prior.save(update_fields=["status", "updated_at"])
        if prior.status != "refunded" and (
            prior.status not in ("cancelled", "expired")
            or unsettled_attempts(prior.id).exists()
        ):
            raise BusinessException("优惠券已使用或被待支付订单占用", 409)
    if order.order_type != "point_recharge" or order.amount < coupon.minimum:
        raise BusinessException(f"此优惠券限积分充值满 {coupon.minimum} 元使用", 422)
    order.amount -= coupon.discount
    order.product_snapshot = {
        **order.product_snapshot,
        "coupon_id": coupon.id,
        "coupon_discount": str(coupon.discount),
    }
    return coupon
