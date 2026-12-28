"""Group-owner views and point allocation built on the existing referral boundary.

Referral companies are the persisted group identity in the current schema.  This
keeps existing invite URLs and historical attribution stable while exposing the
group-owner workflow requested by the product.
"""

from datetime import timedelta
import uuid

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.users_model import UserProfile
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import COMPANY_PREFIX
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def _company(code: str, owner_id: int | None = None):
    query = SystemConfig.objects.filter(config_key=COMPANY_PREFIX + code)
    if owner_id is not None:
        query = query.filter(config_value__recipient_user_id=owner_id)
    row = query.first()
    if row is None:
        raise BusinessException("群组不存在或无权访问", status_code=403)
    return row


def _all_members(code: str):
    return UserProfile.objects.filter(
        metadata__referral__channel_code=code,
        user__status__in=[1, 2],
    ).select_related("user")


def _members(code: str):
    return _all_members(code).filter(user__status=1).filter(
        Q(metadata__referral__group_status="active")
        | Q(metadata__referral__group_status__isnull=True)
    )


def overview(code: str, owner_id: int):
    row = _company(code, owner_id)
    ids = list(_members(code).values_list("user_id", flat=True))
    pool = UserPointAccount.objects.filter(user_id=owner_id).first()
    now = timezone.now()
    distribution = PointTransaction.objects.filter(
        user_id__in=ids,
        transaction_type="group_allocation",
        change_amount__gt=0,
    )
    def allocated(days: int):
        return distribution.filter(created_at__gte=now - timedelta(days=days)).aggregate(
            total=Sum("change_amount")
        )["total"] or 0
    consumed = PointTransaction.objects.filter(
        user_id__in=ids,
        change_amount__lt=0,
        created_at__gte=now - timedelta(days=30),
    ).aggregate(total=Sum("change_amount"))["total"] or 0
    settings = (row.config_value or {}).get("group_settings", {})
    return {
        "code": code,
        "name": row.config_value.get("company_name", code),
        "member_count": len(ids),
        "member_limit": settings.get("member_limit"),
        "points_pool": pool.balance if pool else 0,
        "allocated_last_7_days": allocated(7),
        "allocated_last_30_days": allocated(30),
        "consumed_last_30_days": abs(consumed),
        "abnormal_alerts": [],
        "require_approval": bool(settings.get("require_approval", False)),
    }


def members(code: str, owner_id: int, keyword: str = "", offset: int = 0, limit: int = 30, status: str = "all"):
    _company(code, owner_id)
    query = _all_members(code)
    if keyword:
        query = query.filter(Q(user__account__icontains=keyword) | Q(user__username__icontains=keyword))
    if status == "active":
        query = query.filter(user__status=1)
    elif status == "disabled":
        query = query.filter(user__status=2)
    total = query.count()
    page = list(query.order_by("-user__created_at", "-user_id")[offset : offset + limit])
    accounts = {a.user_id: a for a in UserPointAccount.objects.filter(user_id__in=[p.user_id for p in page])}
    from .channel_reporting_service import masked_member_phones
    phones = masked_member_phones(page)
    last = {}
    for item in PointTransaction.objects.filter(user_id__in=accounts, change_amount__lt=0).order_by("-created_at"):
        last.setdefault(item.user_id, item.created_at)
    return {
        "items": [
            {
                "user_id": p.user_id,
                "account": p.user.account,
                "username": p.user.username or p.user.account,
                "phone_masked": phones.get(p.user_id, ""),
                "role": p.user.role,
                "account_status": p.user.status,
                "last_login_at": p.user.last_login_at,
                "registered_at": p.user.created_at.isoformat(),
                "status": p.metadata.get("referral", {}).get("group_status", "active"),
                "joined_at": p.metadata.get("referral", {}).get("bound_at") or p.user.created_at,
                "balance": accounts.get(p.user_id).balance if p.user_id in accounts else 0,
                "frozen_balance": accounts.get(p.user_id).frozen_balance if p.user_id in accounts else 0,
                "last_consumed_at": last.get(p.user_id),
            }
            for p in page
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def member_detail(code: str, owner_id: int, member_id: int):
    _company(code, owner_id)
    profile = _all_members(code).filter(user_id=member_id).first()
    if profile is None:
        raise BusinessException("该用户不是当前群组成员", status_code=403)
    from .channel_reporting_service import masked_member_phones
    from ..model.generation_model import GenerateTask
    from django.db.models import Count

    account = UserPointAccount.objects.filter(user_id=member_id).first()
    ledger = PointTransaction.objects.filter(user_id=member_id)
    recharges = ledger.filter(Q(transaction_type="order_grant") | Q(transaction_type__startswith="membership_"), change_amount__gt=0).aggregate(total=Sum("change_amount"))
    usage = GenerateTask.objects.filter(user_id=member_id, status="success").aggregate(total=Sum("cost_point"), count=Count("id"))
    return {
        "user_id": member_id, "account": profile.user.account,
        "username": profile.user.username or profile.user.account,
        "phone_masked": masked_member_phones([profile])[member_id],
        "role": profile.user.role, "account_status": profile.user.status,
        "status": (profile.metadata or {}).get("referral", {}).get("group_status", "active"),
        "registered_at": profile.user.created_at,
        "joined_at": (profile.metadata or {}).get("referral", {}).get("bound_at"),
        "last_login_at": profile.user.last_login_at,
        "balance": account.balance if account else 0,
        "frozen_balance": account.frozen_balance if account else 0,
        "total_recharged_points": recharges["total"] or 0,
        "total_consumed_points": usage["total"] or 0,
        "consumed_task_count": usage["count"],
        "recent_transactions": list(ledger.order_by("-created_at", "-id")[:8].values("id", "transaction_no", "transaction_type", "change_amount", "balance_after", "description", "created_at")),
    }


@transaction.atomic
def allocate(code: str, owner_id: int, user_id: int, amount: int, expires_at=None, reason: str = ""):
    if amount <= 0:
        raise BusinessException("分配积分必须大于 0", status_code=422)
    if user_id == owner_id:
        raise BusinessException("不能向群主本人分配积分", status_code=422)
    company = _company(code, owner_id)
    if expires_at and (timezone.is_naive(expires_at) or expires_at <= timezone.now()):
        raise BusinessException("积分有效期必须是未来时间", status_code=422)
    if not _members(code).filter(user_id=user_id).exists():
        raise BusinessException("该用户不是当前群组成员", status_code=422)
    source = UserPointAccount.objects.select_for_update().filter(user_id=owner_id).first()
    target = UserPointAccount.objects.select_for_update().filter(user_id=user_id).first()
    if source is None or target is None or source.balance < amount:
        raise BusinessException("群组积分池余额不足", status_code=409)
    source.balance -= amount
    target.balance += amount
    source.save(update_fields=["balance", "updated_at"])
    target.save(update_fields=["balance", "updated_at"])
    expiry = expires_at or (timezone.now() + timedelta(days=365))
    metadata = {
        "group_code": code,
        "source": "group_allocation",
        "lot_remaining": amount,
        "lot_expires_at": expiry.isoformat(),
        "reason": reason.strip()[:200],
    }
    debit = PointTransaction(
        user_id=owner_id,
        transaction_no=f"GA{uuid.uuid4().hex.upper()}",
        transaction_type="group_allocation",
        change_amount=-amount,
        balance_after=source.balance,
        related_type="group",
        related_id=None,
        description=f"分配给 {user_id}：{reason.strip()[:100]}" if reason.strip() else f"分配给用户 {user_id}",
        metadata={"group_code": code, "target_user_id": user_id, "reason": reason.strip()[:200]},
    )
    from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import track_transaction
    track_transaction(debit)
    debit.save()
    PointTransaction.objects.create(
        user_id=user_id,
        transaction_no=f"GA{uuid.uuid4().hex.upper()}",
        transaction_type="group_allocation",
        change_amount=amount,
        balance_after=target.balance,
        related_type="group_allocation",
        related_id=debit.id,
        description="群组分配积分",
        metadata=metadata,
    )
    return {"user_id": user_id, "amount": amount, "balance": target.balance, "expires_at": expiry}


@transaction.atomic
def allocate_batch(code: str, owner_id: int, items: list[dict], expires_at=None, reason: str = ""):
    if not items or len(items) > 1000:
        raise BusinessException("批量分配名单不能为空且最多 1000 人", status_code=422)
    total = sum(int(item.get("amount", 0)) for item in items)
    if total <= 0:
        raise BusinessException("分配积分必须大于 0", status_code=422)
    # Locking the pool once avoids partial success and keeps the operation
    # atomic while reusing the single-member validation and ledger format.
    source = UserPointAccount.objects.select_for_update().filter(user_id=owner_id).first()
    if source is None or source.balance < total:
        raise BusinessException("群组积分池余额不足", status_code=409)
    results = []
    for item in items:
        results.append(allocate(code, owner_id, int(item["user_id"]), int(item["amount"]), expires_at, reason))
    return {"items": results, "total_amount": total}


@transaction.atomic
def update_settings(code: str, owner_id: int, values: dict):
    row = _company(code, owner_id)
    current = dict(row.config_value or {})
    settings = dict(current.get("group_settings") or {})
    for key in ("company_name", "require_approval", "member_limit", "admins"):
        if key in values:
            settings[key] = values[key]
    if "company_name" in settings:
        current["company_name"] = str(settings["company_name"]).strip()[:100]
    current["group_settings"] = settings
    row.config_value = current
    row.save(update_fields=["config_value", "updated_at"])
    return current
