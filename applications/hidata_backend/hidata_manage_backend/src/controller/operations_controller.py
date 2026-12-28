"""Operations surfaces for coupons, groups and user support."""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import ReferralCoupon
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SupportTicket, SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import COMPANY_PREFIX
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import ADMIN_REQUIRED
from applications.hidata_backend.hidata_manage_backend.src.schema import success_response
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

router = APIRouter(prefix="/api/admin", tags=["admin-operations"])


class CouponTemplateInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    discount: Decimal = Field(gt=0, le=100000)
    minimum: Decimal = Field(ge=0, le=100000)
    validity_days: int = Field(default=30, ge=1, le=3650)
    applicable_products: list[str] = Field(default_factory=list)
    stock: int | None = Field(default=None, ge=0, le=10_000_000)
    enabled: bool = True


class CouponBatchInput(CouponTemplateInput):
    user_ids: list[int] = Field(min_length=1, max_length=10000)


class TicketUpdateInput(BaseModel):
    status: str = Field(pattern="^(open|processing|resolved|closed)$")
    reply: str | None = Field(default=None, max_length=10000)


class PointRulesInput(BaseModel):
    types: list[str] = Field(default_factory=lambda: ["membership", "gift", "group", "recharge"])
    expiry_days: dict[str, int] = Field(default_factory=dict)
    consume_order: list[str] = Field(default_factory=lambda: ["expires_soonest"])


def _template_row(row):
    value = row.config_value or {}
    return {"key": row.config_key.removeprefix("coupon.template."), **value, "updated_at": row.updated_at}


@router.get("/coupons/templates")
@django_db_connection
def list_coupon_templates(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response({"items": [_template_row(row) for row in SystemConfig.objects.filter(config_key__startswith="coupon.template.", status=1).order_by("config_key")]}, "查询成功")


@router.post("/coupons/templates")
@django_db_connection
def save_coupon_template(body: CouponTemplateInput, _admin: AdminIdentity = ADMIN_REQUIRED):
    import uuid
    key = "coupon.template." + uuid.uuid4().hex[:16]
    row = SystemConfig.objects.create(config_key=key, config_value={**body.model_dump(mode="json"), "discount": str(body.discount), "minimum": str(body.minimum)}, status=1 if body.enabled else 2, description=f"优惠券模板：{body.name}")
    return success_response(_template_row(row), "券模板已创建")


@router.post("/coupons/batches")
@django_db_connection
@transaction.atomic
def issue_coupon_batch(body: CouponBatchInput, _admin: AdminIdentity = ADMIN_REQUIRED):
    users = list(User.objects.filter(id__in=body.user_ids, status=1).values_list("id", flat=True))
    if body.stock is not None and len(set(body.user_ids)) > body.stock:
        raise ValueError("发放数量超过券库存")
    if len(users) != len(set(body.user_ids)):
        raise ValueError("存在不可用用户")
    now = timezone.now()
    expires = now + timedelta(days=body.validity_days)
    rows = [ReferralCoupon(owner_id=user_id, signup_id=user_id, discount=body.discount, minimum=body.minimum, expires_at=expires) for user_id in users]
    # signup_id is unique with owner_id; a batch can be safely retried only for
    # users without an existing coupon for the same campaign.
    created = ReferralCoupon.objects.bulk_create(rows, ignore_conflicts=True)
    return success_response({"issued": len(created), "expires_at": expires}, "优惠券已发放")


@router.get("/points/rules")
@django_db_connection
def get_point_rules(_admin: AdminIdentity = ADMIN_REQUIRED):
    row = SystemConfig.objects.filter(config_key="points.rules", status=1).first()
    return success_response(row.config_value if row else {"types": ["membership", "gift", "group", "recharge"], "expiry_days": {}, "consume_order": ["expires_soonest"]}, "查询成功")


@router.put("/points/rules")
@django_db_connection
def save_point_rules(body: PointRulesInput, _admin: AdminIdentity = ADMIN_REQUIRED):
    row, _ = SystemConfig.objects.update_or_create(config_key="points.rules", defaults={"config_value": body.model_dump(), "status": 1, "description": "积分类型、有效期和消耗顺序"})
    return success_response(row.config_value, "积分规则已保存")


@router.get("/coupons")
@django_db_connection
def list_coupons(status: str = Query(default="", max_length=20), offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=200), _admin: AdminIdentity = ADMIN_REQUIRED):
    query = ReferralCoupon.objects.select_related("owner", "order").order_by("-id")
    now = timezone.now()
    if status == "available":
        query = query.filter(order__isnull=True, expires_at__gt=now)
    elif status == "used":
        query = query.filter(order__status__in=["paid", "refunded"])
    elif status == "expired":
        query = query.filter(expires_at__lte=now)
    total = query.count()
    items = [{"id": c.id, "owner_id": c.owner_id, "account": c.owner.account, "discount": str(c.discount), "minimum": str(c.minimum), "expires_at": c.expires_at, "order_no": c.order.order_no if c.order else None} for c in query[offset : offset + limit]]
    return success_response({"items": items, "total": total, "offset": offset, "limit": limit}, "查询成功")


@router.post("/coupons/{coupon_id}/revoke")
@django_db_connection
@transaction.atomic
def revoke_coupon(coupon_id: int, _admin: AdminIdentity = ADMIN_REQUIRED):
    coupon = ReferralCoupon.objects.select_for_update().filter(id=coupon_id).first()
    if coupon is None:
        from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
        raise BusinessException("优惠券不存在", status_code=404)
    if coupon.order_id:
        raise ValueError("已核销优惠券不能撤销")
    coupon.expires_at = timezone.now()
    coupon.save(update_fields=["expires_at"])
    return success_response({"id": coupon.id, "status": "revoked"}, "优惠券已撤销")


@router.get("/groups")
@django_db_connection
def list_groups(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import overview
    items = []
    for row in SystemConfig.objects.filter(config_key__startswith=COMPANY_PREFIX, status=1).order_by("-id"):
        code = row.config_value.get("code", row.config_key.removeprefix(COMPANY_PREFIX))
        try:
            item = overview(code, int(row.config_value["recipient_user_id"]))
        except Exception:
            item = {"code": code, "name": row.config_value.get("company_name", code), "member_count": 0, "points_pool": 0}
        items.append(item)
    return success_response({"items": items}, "查询成功")


@router.get("/support/tickets")
@django_db_connection
def admin_tickets(status: str = "", offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=200), _admin: AdminIdentity = ADMIN_REQUIRED):
    query = SupportTicket.objects.select_related("user").order_by("-created_at")
    if status:
        query = query.filter(status=status)
    total = query.count()
    return success_response({"items": [{"id": t.id, "user_id": t.user_id, "account": t.user.account, "subject": t.subject, "description": t.description, "status": t.status, "priority": t.priority, "reply": t.reply, "created_at": t.created_at, "updated_at": t.updated_at} for t in query[offset : offset + limit]], "total": total}, "查询成功")


@router.patch("/support/tickets/{ticket_id}")
@django_db_connection
@transaction.atomic
def update_ticket(ticket_id: int, body: TicketUpdateInput, _admin: AdminIdentity = ADMIN_REQUIRED):
    ticket = SupportTicket.objects.select_for_update().filter(id=ticket_id).first()
    if ticket is None:
        from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
        raise BusinessException("问题单不存在", status_code=404)
    ticket.status = body.status
    ticket.reply = body.reply
    ticket.resolved_at = timezone.now() if body.status in {"resolved", "closed"} else None
    ticket.save(update_fields=["status", "reply", "resolved_at", "updated_at"])
    return success_response({"id": ticket.id, "status": ticket.status, "reply": ticket.reply}, "问题单已更新")
