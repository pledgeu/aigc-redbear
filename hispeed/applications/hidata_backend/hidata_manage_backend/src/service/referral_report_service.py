"""Company-attributed users and their lifetime recharge/purchase records."""

from decimal import Decimal

from django.db.models import Count, Max, Q, Sum

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
)
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
    find_company,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def company_user_ids(code):
    # Disabled companies retain their historical users and financial records.
    company = find_company(code, active_only=False)
    if not company:
        raise BusinessException("公司不存在", status_code=404)
    return UserProfile.objects.filter(
        metadata__referral__channel_code=company["code"]
    ).values("user_id")


def list_company_users(code, offset=0, limit=30):
    users = User.objects.filter(id__in=company_user_ids(code)).order_by(
        "-created_at", "-id"
    )
    total = users.count()
    page = list(users[offset : offset + limit])
    ids = [user.id for user in page]
    accounts = {
        row.user_id: row
        for row in UserPointAccount.objects.filter(user_id__in=ids)
    }
    # Aggregate orders separately so joining balances never multiplies amounts.
    payments = {
        row["user_id"]: row
        for row in Order.objects.filter(
            user_id__in=ids,
            status="paid",
            currency="CNY",
            order_type__in=["point_recharge", "plan_purchase"],
        ).values("user_id").annotate(
            recharge_amount=Sum("amount", filter=Q(order_type="point_recharge")),
            plan_amount=Sum("amount", filter=Q(order_type="plan_purchase")),
            paid_order_count=Count("id"),
            last_paid_at=Max("paid_at"),
        )
    }
    items = []
    for user in page:
        account = accounts.get(user.id)
        payment = payments.get(user.id, {})
        items.append({
            "id": user.id,
            "account": user.account,
            "username": user.username or "",
            "status": user.status,
            "created_at": user.created_at.isoformat(),
            "points_balance": account.balance if account else 0,
            "frozen_points": account.frozen_balance if account else 0,
            "recharge_amount": format(payment.get("recharge_amount") or Decimal("0"), ".2f"),
            "plan_amount": format(payment.get("plan_amount") or Decimal("0"), ".2f"),
            "paid_order_count": payment.get("paid_order_count", 0),
            "last_paid_at": payment["last_paid_at"].isoformat()
            if payment.get("last_paid_at") else None,
        })
    return {"items": items, "total": total}


def list_company_user_orders(code, user_id, offset=0, limit=20):
    if not User.objects.filter(id=user_id, id__in=company_user_ids(code)).exists():
        raise BusinessException("该公司下不存在此用户", status_code=404)
    orders = Order.objects.filter(
        user_id=user_id, order_type__in=["point_recharge", "plan_purchase"]
    ).order_by("-created_at", "-id")
    return {
        "total": orders.count(),
        "items": [{
            "order_no": order.order_no,
            "order_type": order.order_type,
            "amount": str(order.amount),
            "currency": order.currency,
            "status": order.status,
            "created_at": order.created_at.isoformat(),
            "paid_at": order.paid_at.isoformat() if order.paid_at else None,
        } for order in orders[offset : offset + limit]],
    }
