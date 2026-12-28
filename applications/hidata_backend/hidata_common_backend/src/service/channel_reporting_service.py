"""Read-only channel reporting; every partner request is scoped by server identity."""

from datetime import datetime
from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.db.models import Q, Sum

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    Payment,
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    UserProfile,
    PhoneIdentity,
    User,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
    add_months,
    membership_for_user,
)
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
    COMPANY_PREFIX,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def masked_member_phones(profiles):
    identities = dict(PhoneIdentity.objects.filter(user_id__in=[p.user_id for p in profiles]).values_list("user_id", "phone"))
    result = {}
    for profile in profiles:
        phone = str(identities.get(profile.user_id) or profile.phone or "").strip()
        result[profile.user_id] = phone[:3] + "****" + phone[-4:] if len(phone) == 11 and phone.isdigit() else ("****" if phone else "")
    return result


def companies_for_user(user_id):
    # A legacy payout recipient is not a dedicated school/company login.
    # Platform operators manage these records through the admin console.
    from ..utils.admin_access import ADMIN_ACCOUNTS
    if User.objects.filter(id=user_id).filter(
        Q(account__in=ADMIN_ACCOUNTS) | Q(role__in=["admin", "super_admin"])
    ).exists():
        return []
    return list(
        SystemConfig.objects.filter(
            config_key__startswith=COMPANY_PREFIX,
            config_value__recipient_user_id=user_id,
        ).order_by("id")
    )


def public_company(row):
    data = row.config_value
    return {
        "code": data["code"],
        "invite_code": data.get("invite_code") or data["code"],
        "company_name": data["company_name"],
        "enabled": row.status == 1,
        "promotion_url": data["landing_url"].rstrip("/")
        + "/"
        + quote(data.get("invite_code") or data["code"], safe=""),
    }


def require_company(user_id, code):
    row = SystemConfig.objects.filter(
        config_key=COMPANY_PREFIX + code, config_value__recipient_user_id=user_id
    ).first()
    if row is None:
        raise BusinessException("无权查看该渠道数据", status_code=403)
    return row


@consistent_billing_read
def members(code, *, keyword="", offset=0, limit=30):
    profiles = (
        UserProfile.objects.filter(metadata__referral__channel_code=code)
        .select_related("user")
        .order_by("-user__created_at", "-user_id")
    )
    if keyword:
        profiles = profiles.filter(
            Q(user__username__icontains=keyword) | Q(user__account__icontains=keyword)
        )
    total = profiles.count()
    page = list(profiles[offset : offset + limit])
    phones = masked_member_phones(page)
    ids = [p.user_id for p in page]
    accounts = {a.user_id: a for a in UserPointAccount.objects.filter(user_id__in=ids)}
    items = []
    for profile in page:
        account = accounts.get(profile.user_id)
        tag = membership_for_user(profile.user_id)
        items.append(
            {
                "user_id": profile.user_id,
                "account": profile.user.account,
                "username": profile.user.username or profile.user.account,
                "phone_masked": phones.get(profile.user_id, ""),
                "registered_at": profile.user.created_at.isoformat(),
                "bound_at": profile.metadata["referral"].get("bound_at"),
                "membership": tag["tier"],
                "billing_period": tag.get("billing_period"),
                "membership_expires_at": tag["expires_at"],
                "balance": account.balance if account else 0,
                "frozen_balance": account.frozen_balance if account else 0,
            }
        )
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@consistent_billing_read
def reporting(code, *, month="", offset=0, limit=30):
    # Orders retain the channel frozen at creation. Reassignment never transfers historic receipts.
    orders = Order.objects.filter(metadata__referral__company_code=code)
    payments = Payment.objects.filter(
        order__in=orders, status__in=["success", "refunded"]
    )
    commissions = orders.filter(
        metadata__commission__status__in=["pending", "cancelled"]
    )
    if month:
        try:
            start = datetime.strptime(month, "%Y-%m").replace(
                tzinfo=ZoneInfo("Asia/Shanghai")
            )
            end = add_months(start, 1)
        except ValueError:
            raise BusinessException("月份格式不正确", status_code=422)
        payments = payments.filter(paid_at__gte=start, paid_at__lt=end)
        commissions = commissions.filter(paid_at__gte=start, paid_at__lt=end)
    totals = []
    for currency in payments.values_list("currency", flat=True).distinct():
        query = payments.filter(currency=currency)
        totals.append(
            {
                "currency": currency,
                "paid_amount": str(
                    query.filter(status="success", order__status="paid").aggregate(
                        v=Sum("amount")
                    )["v"]
                    or Decimal("0.00")
                ),
                "refunded_amount": str(
                    query.filter(
                        Q(status="refunded") | Q(order__status="refunded")
                    ).aggregate(v=Sum("amount"))["v"]
                    or Decimal("0.00")
                ),
            }
        )
    page = list(
        payments.select_related("order", "user").order_by("-paid_at", "-id")[
            offset : offset + limit
        ]
    )
    # Each successful receipt is shown once using its canonical payment identity, even if one order has multiple receipts.
    grants = {
        row["metadata__payment_no"]: row["points"]
        for row in PointTransaction.objects.filter(
            related_type="order",
            change_amount__gt=0,
            metadata__payment_no__in=[p.payment_no for p in page],
        )
        .values("metadata__payment_no")
        .annotate(points=Sum("change_amount"))
    }
    rows = [
        {
            "payment_no": p.payment_no,
            "order_no": p.order.order_no,
            "user_id": p.user_id,
            "account": p.user.account,
            "username": p.user.username or p.user.account,
            "order_type": p.order.order_type,
            "product_name": p.order.subject,
            "amount": str(p.amount),
            "currency": p.currency,
            "status": "refunded"
            if p.status == "refunded" or p.order.status == "refunded"
            else "success",
            "paid_at": p.paid_at.isoformat() if p.paid_at else None,
            "credited_points": grants.get(p.payment_no, 0),
        }
        for p in page
    ]
    pending = Decimal("0.00")
    cancelled = Decimal("0.00")
    for order in commissions.only("metadata", "status").iterator():
        entry = order.metadata["commission"]
        if order.status == "refunded" or entry["status"] == "cancelled":
            cancelled += Decimal(entry["amount"])
        else:
            pending += Decimal(entry["amount"])
    ledger = []
    for order in commissions.select_related("user").order_by("-paid_at", "-id")[
        offset : offset + limit
    ]:
        entry = order.metadata["commission"]
        ledger.append(
            {
                "order_no": order.order_no,
                "username": order.user.username or order.user.account,
                "account": order.user.account,
                "base_amount": entry["base_amount"],
                "rate_percent": entry["rate_percent"],
                "amount": entry["amount"],
                "status": "cancelled"
                if order.status == "refunded"
                else entry["status"],
                "paid_at": order.paid_at.isoformat() if order.paid_at else None,
            }
        )
    return {
        "items": rows,
        "total": payments.count(),
        "totals": totals,
        "commission_items": ledger,
        "commission_total": commissions.count(),
        "pending_commission": str(pending),
        "cancelled_commission": str(cancelled),
    }


@consistent_billing_read
def member_consumption(code, owner_id, member_id, *, offset=0, limit=30):
    """Return a member's generation and point usage after owner scoping."""
    require_company(owner_id, code)
    if not UserProfile.objects.filter(user_id=member_id, metadata__referral__channel_code=code).exists():
        raise BusinessException("该用户不属于当前渠道", status_code=403)
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    tasks = GenerateTask.objects.filter(user_id=member_id).select_related("model").order_by("-created_at", "-id")
    total = tasks.count()
    return {
        "items": [
            {
                "task_id": task.task_id,
                "title": task.title or "未命名创作",
                "model_name": task.model.name if task.model else "已下架模型",
                "status": task.status,
                "cost_point": task.cost_point if task.status == "success" else 0,
                "created_at": task.created_at,
            }
            for task in tasks[offset : offset + limit]
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }
