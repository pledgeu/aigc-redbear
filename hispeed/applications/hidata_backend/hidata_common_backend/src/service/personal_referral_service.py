"""Personal invitations and points earned from a friend's credited order grants."""

from decimal import Decimal
from uuid import uuid4

from django.db import transaction
from django.db.models import Q, Sum

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    PointTransaction,
    Order,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    PersonalInvitation,
    User,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

from .referral_coupon_service import issue_signup_coupons


def new_code():
    return "P-" + uuid4().hex[:20].upper()


def inviter_for_code(code):
    inviter = PersonalInvitation.objects.filter(
        code=code.upper(), user__status=1
    ).first()
    if not inviter:
        raise BusinessException("个人邀请码不存在或已停用", 422)
    return inviter.user_id


@transaction.atomic
def bind_invitation(user_id, code):
    inviter_id = inviter_for_code(code)
    if inviter_id == user_id:
        raise BusinessException("不能使用自己的邀请码", 422)
    invitation, _ = PersonalInvitation.objects.select_for_update().get_or_create(
        user_id=user_id, defaults={"code": new_code()}
    )
    if invitation.inviter_id:
        raise BusinessException("邀请码已绑定，不能重复修改", 409)
    invitation.inviter_id = inviter_id
    invitation.registration_attribution = True
    invitation.save(update_fields=["inviter_id", "registration_attribution"])
    issue_signup_coupons(user_id, inviter_id)
    credit_signup_reward(user_id, inviter_id)


def reward_user_label(user_id):
    user = User.objects.get(pk=user_id)
    return f"{user.username or user.account}（ID: {user_id}）"


@transaction.atomic
def credit_signup_reward(user_id, inviter_id):
    account, _ = UserPointAccount.objects.select_for_update().get_or_create(user_id=inviter_id)
    identity = {"user_id": inviter_id, "transaction_type": "referral_reward", "related_type": "referral_signup", "related_id": user_id}
    if PointTransaction.objects.filter(**identity).exists():
        return
    account.balance += 50
    account.save(update_fields=["balance", "updated_at"])
    PointTransaction.objects.create(
        **identity, transaction_no="IR" + uuid4().hex, change_amount=50,
        balance_after=account.balance,
        description=f"用户 {reward_user_label(user_id)} 注册赠送积分",
        metadata={"source": "personal_invitation_signup", "invited_user_id": user_id},
    )


@transaction.atomic
def record_login_invitation(user_id, code):
    # Login never assigns attribution; users explicitly bind from their account panel.
    return


def invitation_summary(user_id):
    if not User.objects.filter(id=user_id, status=1).exists():
        raise BusinessException("账号不可用", 403)
    invitation, _ = PersonalInvitation.objects.get_or_create(
        user_id=user_id, defaults={"code": new_code()}
    )
    rewards = PointTransaction.objects.filter(
        user_id=user_id, transaction_type__in=["referral_reward", "referral_reversal"]
    )
    pending = sum((Decimal(row["commission"]["amount"]) for row in Order.objects.filter(
        metadata__commission__kind="personal",
        metadata__commission__recipient_user_id=user_id,
        metadata__commission__status="pending",
        status="paid",
    ).values_list("metadata", flat=True).iterator()), Decimal("0"))
    return {
        "code": invitation.code,
        "invited_count": PersonalInvitation.objects.filter(inviter_id=user_id).count(),
        "earned_points": rewards.aggregate(total=Sum("change_amount"))["total"] or 0,
        "pending_commission_amount": str(pending),
    }


def reward_rate(order):
    if order.order_type == "point_recharge":
        return 5
    if order.order_type != "plan_purchase":
        return 0
    features = (order.product_snapshot or {}).get("features", {})
    period = features.get("billing_period")
    if period:
        return {"monthly": 5, "quarterly": 10, "yearly": 20}.get(period, 0)
    return {1: 5, 3: 10, 12: 20}.get(features.get("duration_months"), 0)


def attach_reward_policy(order):
    rate = reward_rate(order)
    if rate:
        inviter_id = (
            PersonalInvitation.objects.filter(user_id=order.user_id, registration_attribution=True)
            .values_list("inviter_id", flat=True)
            .first()
        )
        if inviter_id and inviter_id != order.user_id:
            policy = {"inviter_id": inviter_id, "rate": rate}
            if order.order_type == "point_recharge":
                policy.update(basis="paid_cny", eligibility="every_recharge",
                              rule_version="referral-points-20261124", settlement_method="points")
            order.metadata = {
                **(order.metadata or {}),
                "personal_referral": policy,
            }


def reward_entries(order, inviter_id):
    return PointTransaction.objects.filter(
        user_id=inviter_id,
        transaction_type="referral_reward",
        related_id=order.id,
        related_type__startswith="referral_grant_",
    )


def credit_grant_reward(order, grant):
    """Called in the same transaction as the grant, under the buyer's account lock."""
    policy = (order.metadata or {}).get("personal_referral")
    if not policy or grant.change_amount <= 0:
        return
    if policy.get("settlement_method") == "undecided":
        from django.utils import timezone
        from .referral_service import record_first_payment_commission

        record_first_payment_commission(order, timezone.now())
        return
    if not policy.get("inviter_id") or not policy.get("rate"):
        return
    inviter_id, rate = policy["inviter_id"], policy["rate"]
    account, _ = UserPointAccount.objects.select_for_update().get_or_create(
        user_id=inviter_id
    )
    rewards = reward_entries(order, inviter_id)
    source = f"referral_grant_{grant.id}"
    if rewards.filter(metadata__grant_id=grant.id).exists():
        return
    # Carry fractional points into later instalments of this same order.
    credited = PointTransaction.objects.filter(
        Q(transaction_type="order_grant")
        | Q(transaction_type__startswith="membership_"),
        user_id=order.user_id,
        related_type="order",
        related_id=order.id,
    ).aggregate(total=Sum("change_amount"))["total"]
    previous = rewards.aggregate(total=Sum("change_amount"))["total"] or 0
    if policy.get("basis") == "paid_cny":
        from .orders_service import OrdersService

        # One reward per collected recharge, independent of package bonuses.
        points = int(Decimal(order.amount) * OrdersService.POINTS_PER_YUAN * rate / 100)
    else:
        points = credited * rate // 100 - previous
    if points <= 0:
        return
    account.balance += points
    account.save(update_fields=["balance", "updated_at"])
    PointTransaction.objects.create(
        user_id=inviter_id,
        transaction_no="IR" + uuid4().hex,
        transaction_type="referral_reward",
        change_amount=points,
        balance_after=account.balance,
        related_type=source,
        related_id=order.id,
        description=f"用户 {reward_user_label(order.user_id)} 充值赠送积分（返利 {rate}%）",
        metadata={"grant_id": grant.id, "rate": rate, "credited_total": credited, "invited_user_id": order.user_id},
    )


def reverse_order_rewards(order):
    """Run under the buyer lock, in the same transaction as the order refund."""
    policy = (order.metadata or {}).get("personal_referral")
    if not policy:
        return
    inviter_id = policy["inviter_id"]
    identity = dict(
        user_id=inviter_id,
        transaction_type="referral_reversal",
        related_type="referral_order",
        related_id=order.id,
    )
    if PointTransaction.objects.filter(**identity).exists():
        return
    amount = (
        reward_entries(order, inviter_id).aggregate(total=Sum("change_amount"))["total"]
        or 0
    )
    if not amount:
        return
    account = UserPointAccount.objects.select_for_update().get(user_id=inviter_id)
    # Rewards have no expiry. Preserve all remaining paid lots when reversing them.
    lots = PointTransaction.objects.filter(
        user_id=inviter_id, metadata__lot_remaining__gt=0
    )
    reserved = sum(lots.values_list("metadata__lot_remaining", flat=True))
    if account.balance - reserved < amount:
        raise BusinessException("邀请返利积分已使用，请先完成财务核对", 409)
    account.balance -= amount
    account.save(update_fields=["balance", "updated_at"])
    PointTransaction.objects.create(
        **identity,
        transaction_no="RV" + uuid4().hex,
        change_amount=-amount,
        balance_after=account.balance,
        description="好友订单退款，收回返利积分",
    )
