from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection as admin_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    Plan,
    PointTransaction,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
)
from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
    MEMBER_LABELS,
    MEMBERSHIP_KEY,
    MembershipTag,
    membership_for_user,
    prd_plans,
)
from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import (
    MODULES,
    ModuleTariff,
    commercial_context,
    read_tariff,
    tariff_key,
)
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import (
    PricingService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED, PAYMENT_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.service.admin_audit_service import (
    AdminAudit,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity
from applications.hidata_backend.shared.providers import hispeed
from applications.shared import redbearhub_video

router = APIRouter(prefix="/api/admin")


def audit(admin, action, resource_id, before, after):
    AdminAudit.record(
        admin=User.objects.get(id=admin.user_id),
        action=action,
        resource_type="model"
        if action.startswith("model.")
        else "membership"
        if action.startswith("membership.")
        else "pricing",
        resource_id=resource_id[:100],
        metadata={"resource": resource_id, "before": before, "after": after},
    )


def validate_module(module):
    if module not in MODULES:
        raise BusinessException("未知定价模块", status_code=422)


def pricing_item(model, module):
    base = model.pricing_config
    media_type = model.model_type
    config, commercial = commercial_context(
        module=module, model_code=model.code, media_type=media_type, pricing_config=base
    )
    exact = read_tariff(module, model.code)
    item = {
        "model_code": model.code,
        "name": model.name,
        "media_type": media_type,
        "module": module,
        "revision": exact.revision if exact else 0,
        "sale": commercial.get("sale"),
        "source": commercial["source"],
        "cost_config": config,
        "has_cost_override": bool(exact and exact.cost_config),
        "cost_basis": config.get("cost_basis", "unknown"),
        "cost_source": config.get("provider_price_source", "未提供成本来源"),
        "currency": config.get("currency", "CNY"),
        "sample": None,
        "error": None,
    }
    if hispeed.uses_hispeed_catalog() and model.code.startswith(hispeed.PREFIX):
        # Listing the catalog must not upload materials or request synthetic quotes.
        if hispeed.REDBEARHUB and media_type == "video" and redbearhub_video.enabled():
            rates = list(redbearhub_video.public_rows({model.code}))
            item.update(source="redbearhub_terminal", cost_source="RedBear Hub 视频终端价",
                        cost_basis="终端价" if rates else "未定价", has_cost_override=False,
                        video_prices=rates, sale=None)
            return item
        item.update(cost_source="RedBear Hub 按本站配置的单次积分结算" if hispeed.REDBEARHUB else "HiSpeed 实时询价，按实际积分回执结算", has_cost_override=False)
        return item
    from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import catalog_sample
    sample = catalog_sample(model.code)
    if sample is not None:
        item["sample"] = sample
        return item
    params = dict(model.default_params or {})
    params.update(max_images=1, n=1)
    params.setdefault("duration", 5)
    params.setdefault("max_tokens", 1000)
    try:
        quote = PricingService.calculate_quote(
            pricing_config=config,
            params=params,
            input_files=[],
            prompt="示例",
            commercial=commercial,
        )
        item["sample"] = {
            "params": params,
            "cost_cny": str(quote.provider_cost_cny),
            "sale_cny": str(quote.sale_amount_cny),
            "points": quote.point,
        }
    except (BusinessException, ValueError) as exc:
        item["error"] = str(exc)
    return item


def _pricing_models(model_code=None):
    models = AiModel.objects
    if model_code is not None:
        models = models.select_for_update(of=("self",))
    models = models.only("id", "code", "name", "model_type", "pricing_config", "default_params")
    if model_code is not None:
        models = models.filter(code=model_code)
    if hispeed.uses_hispeed_catalog():
        return models.filter(
            status=1, provider__code=hispeed.PROVIDER_CODE, provider__status=1,
            code__startswith=hispeed.PREFIX, pricing_config__has_key=hispeed.PROVIDER_CODE,
        )
    return models.exclude(status=3)


@router.get("/pricing")
@admin_db_connection
def list_pricing(
    module: str = "canvas",
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    from django.db.models import Q

    validate_module(module)
    models = _pricing_models().order_by("model_type", "code")
    if keyword.strip():
        models = models.filter(
            Q(code__icontains=keyword.strip()) | Q(name__icontains=keyword.strip())
        )
    return success_response(
        {
            "modules": MODULES,
            "items": [pricing_item(model, module) for model in models],
        },
        "查询成功",
    )


@router.put("/pricing/{module}/{model_code}")
@admin_db_connection
def save_pricing(
    module: str,
    model_code: str,
    body: ModuleTariff,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    validate_module(module)
    if hispeed.uses_hispeed_catalog():
        if body.cost_config is not None or body.sale.mode != "multiplier":
            raise BusinessException("此渠道只能设置售价倍率", status_code=422)
    else:
        from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import validate_tariff
        validate_tariff(model_code, body)
    with transaction.atomic():
        # Lock the model even before the first tariff exists to serialize inserts.
        model = _pricing_models(model_code).first()
        if not model:
            raise BusinessException("模型不存在", status_code=404)
        if hispeed.REDBEARHUB and model.model_type == "video" and redbearhub_video.enabled():
            raise BusinessException("视频按终端价格表结算，不能叠加售价倍率", 422)
        previous = read_tariff(module, model_code)
        if body.revision != (previous.revision if previous else 0):
            raise BusinessException(
                "价格已被其他管理员修改，请刷新后重试", status_code=409
            )
        if body.sale.mode == "fixed" and model.model_type not in {"image", "video"}:
            raise BusinessException("固定单价仅支持按张图片或按条视频", status_code=422)
        if body.sale.mode == "fixed" and body.sale.billing_unit == "second" and model.model_type != "video":
            raise BusinessException("按秒售价仅支持视频", status_code=422)
        if (previous and previous.sale.billing_unit == "second"
                and "billing_unit" not in body.sale.model_fields_set):
            raise BusinessException("该模型使用按秒定价，请刷新管理页面后修改", status_code=409)
        if body.cost_config is not None:
            PricingService._validate_model_pricing(body.cost_config)
        saved = body.model_copy(update={"revision": body.revision + 1}).model_dump(
            mode="json"
        )
        SystemConfig.objects.update_or_create(
            config_key=tariff_key(module, model_code),
            defaults={
                "config_value": saved,
                "status": 1,
                "is_public": False,
                "description": f"{MODULES[module]} / {model_code} 成本与售价",
            },
        )
        audit(
            admin,
            "pricing.update",
            f"{module}/{model_code}",
            previous.model_dump(mode="json") if previous else None,
            saved,
        )
    return success_response(
        pricing_item(model, module), "价格已生效，已提交任务保持原报价"
    )


@router.get("/membership/definitions")
@admin_db_connection
def membership_definitions(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(
        {
            "tiers": MEMBER_LABELS,
            "channel_factor": "0.7",
            "plans": [
                {**item, "price_amount": str(item["price_amount"])}
                for item in prd_plans()
            ],
        },
        "查询成功",
    )


class InstallPlans(BaseModel):
    team_seats: int = Field(ge=1, le=10000)
    update_existing: bool = False


@router.post("/membership/plans/initialize")
@admin_db_connection
def initialize_plans(body: InstallPlans, admin: AdminIdentity = ADMIN_REQUIRED):
    created = []
    updated = []
    changes = []
    with transaction.atomic():
        for item in prd_plans(body.team_seats):
            code = item.pop("code")
            plan, is_new = Plan.objects.select_for_update().get_or_create(
                code=code, defaults=item
            )
            if is_new:
                created.append(code)
            elif body.update_existing:
                before = {
                    "price_amount": str(plan.price_amount),
                    "monthly_points": plan.monthly_points,
                    "features": plan.features,
                    "description": plan.description,
                }
                # Retain operational quotas, listing status and unrelated features.
                plan.price_amount = item["price_amount"]
                plan.monthly_points = item["monthly_points"]
                plan.currency = item["currency"]
                plan.features = {**(plan.features or {}), **item["features"]}
                if (
                    not plan.description
                    or plan.description
                    == "会员权益每月发放，当期有效；充值权益有效期两年。"
                ):
                    plan.description = item["description"]
                plan.save(
                    update_fields=[
                        "price_amount",
                        "monthly_points",
                        "currency",
                        "features",
                        "description",
                        "updated_at",
                    ]
                )
                updated.append(code)
                changes.append(
                    {
                        "code": code,
                        "before": before,
                        "after": {
                            "price_amount": str(plan.price_amount),
                            "monthly_points": plan.monthly_points,
                            "features": plan.features,
                            "description": plan.description,
                        },
                    }
                )
        audit(
            admin,
            "membership.plans.initialize",
            "prd-2026-10-09-v2",
            None,
            {
                "created": created,
                "updated": updated,
                "changes": changes,
                "team_seats": body.team_seats,
            },
        )
    return success_response(
        {"created": created, "updated": updated},
        "新版套餐已保存，历史订单及已购买权益保持不变",
    )


@router.get("/users/{user_id}/membership")
@admin_db_connection
def get_membership(user_id: int, _admin: AdminIdentity = ADMIN_REQUIRED):
    if not User.objects.filter(id=user_id).exists():
        raise BusinessException("用户不存在", status_code=404)
    return success_response(membership_for_user(user_id), "查询成功")


@router.put("/users/{user_id}/membership")
@admin_db_connection
def save_membership(
    user_id: int, body: MembershipTag, admin: AdminIdentity = ADMIN_REQUIRED
):
    with transaction.atomic():
        user = User.objects.select_for_update().filter(id=user_id).first()
        if not user:
            raise BusinessException("用户不存在", status_code=404)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        metadata = dict(profile.metadata or {})
        before = metadata.get(MEMBERSHIP_KEY)
        from django.utils import timezone

        metadata["membership_tag_updated_at"] = timezone.now().isoformat()
        metadata[MEMBERSHIP_KEY] = body.model_dump(mode="json")
        profile.metadata = metadata
        profile.save(update_fields=["metadata", "updated_at"])
        audit(
            admin, "membership.update", str(user_id), before, metadata[MEMBERSHIP_KEY]
        )
    return success_response(membership_for_user(user_id), "会员标签已保存")


@router.get("/membership/channel-summary")
@admin_db_connection
def channel_summary(
    month: str = Query(pattern=r"^\d{4}-\d{2}$"), _admin: AdminIdentity = ADMIN_REQUIRED
):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
        add_months,
    )

    try:
        start = datetime.strptime(month, "%Y-%m").replace(
            tzinfo=ZoneInfo("Asia/Shanghai")
        )
    except ValueError:
        raise BusinessException("月份格式不正确", status_code=422)
    end = add_months(start, 1)
    groups = {}

    def group(tag):
        key = tag.get("channel_code")
        if not key:
            return None
        return groups.setdefault(
            key,
            {
                "channel_code": key,
                "channel_name": tag.get("channel_name", key),
                "recharge_amount": Decimal(0),
                "grant_points": 0,
                "consumed_points": 0,
                "orders": 0,
            },
        )

    for order in Order.objects.filter(
        status="paid", paid_at__gte=start, paid_at__lt=end
    ).iterator():
        row = group((order.metadata or {}).get("membership", {}))
        if row is not None:
            row["recharge_amount"] += order.amount
            row["orders"] += 1
    for credit in PointTransaction.objects.filter(
        change_amount__gt=0,
        related_type="order",
        created_at__gte=start,
        created_at__lt=end,
    ).iterator():
        row = group((credit.metadata or {}).get("membership", {}))
        if row is not None:
            row["grant_points"] += credit.change_amount
    for task in GenerateTask.objects.filter(
        status="success", finished_at__gte=start, finished_at__lt=end
    ).iterator():
        row = group((task.pricing_snapshot or {}).get("membership", {}))
        if row is not None:
            row["consumed_points"] += task.cost_point
    return success_response(
        {
            "month": month,
            "items": [
                {**row, "recharge_amount": str(row["recharge_amount"])}
                for row in groups.values()
            ],
        },
        "查询成功",
    )


class FinanceSettlement(BaseModel):
    user_id: int = Field(gt=0)
    plan_code: str = Field(min_length=1, max_length=50)
    reference: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")


@router.post("/membership/finance-settlement", dependencies=[PAYMENT_REQUIRED], include_in_schema=False)
@admin_db_connection
def finance_settlement(body: FinanceSettlement, admin: AdminIdentity = ADMIN_REQUIRED):
    """Record a confirmed finance collection; reference is the idempotency key."""
    from types import SimpleNamespace

    from django.utils import timezone

    from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
        BillingMapper,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        UserPointAccount,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.orders_service import (
        OrdersService,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.payment_service import (
        PaymentService,
    )

    with transaction.atomic():
        user = (
            User.objects.select_for_update().filter(id=body.user_id, status=1).first()
        )
        if not user:
            raise BusinessException("用户不存在或已禁用", status_code=404)
        previous = Order.objects.filter(
            user_id=user.id, idempotency_key=f"finance:{body.reference}"
        ).first()
        if previous:
            if (previous.product_snapshot or {}).get("code") != body.plan_code:
                raise BusinessException("财务流水号已用于其他套餐", status_code=409)
            return success_response(
                {"order_no": previous.order_no, "amount": str(previous.amount)},
                "该流水已结算",
            )
        tag = membership_for_user(user.id)
        if tag["sales_channel"] != "channel":
            raise BusinessException("仅渠道会员使用财务结算", status_code=422)
        plan = Plan.objects.filter(code=body.plan_code, status=1).first()
        if not plan or plan.price_amount <= 0:
            raise BusinessException("请选择有效付费套餐", status_code=422)
        if plan.currency != "CNY":
            raise BusinessException("渠道财务结算仅支持人民币套餐", status_code=422)
        now = timezone.now()
        order = Order(
            user=user,
            order_no=OrdersService._generate_order_no(),
            idempotency_key=f"finance:{body.reference}",
            order_type="plan_purchase",
            plan=plan,
            subject=plan.name,
            grant_points=plan.monthly_points,
            amount=(plan.price_amount * Decimal("0.7")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
            currency=plan.currency,
            status="paid",
            paid_at=now,
            product_snapshot=OrdersService._build_product_snapshot(plan),
            metadata={
                "membership": tag,
                "settlement_mode": "finance",
                "finance_reference": body.reference,
                "price_factor": "0.7",
            },
        )
        from applications.hidata_backend.hidata_common_backend.src.service.personal_referral_service import attach_reward_policy

        attach_reward_policy(order)
        order.save()
        UserPointAccount.objects.get_or_create(user=user)
        account = BillingMapper.get_point_account_for_update(user.id)
        finance = SimpleNamespace(payment_no=body.reference, channel="finance")
        PaymentService._activate_order_subscription(order, finance, now)
        PaymentService._grant_order_points(order, finance, account, now)
        audit(
            admin,
            "membership.finance_settlement",
            order.order_no,
            None,
            {
                "user_id": user.id,
                "reference": body.reference,
                "amount": str(order.amount),
            },
        )
    return success_response(
        {"order_no": order.order_no, "amount": str(order.amount)},
        "财务收款已登记，会员权益已生效",
    )
