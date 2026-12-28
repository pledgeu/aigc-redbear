from decimal import Decimal

from django.db import transaction
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection as admin_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.commercial_controller import (
    audit,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

router = APIRouter(prefix="/api/admin")


class ReferralCompanyInput(BaseModel):
    company_name: str = Field(min_length=1, max_length=100)
    recipient_user_id: int | None = Field(default=None, gt=0)
    account: str | None = Field(default=None, min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    landing_url: str = Field(min_length=1, max_length=500)
    enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def normalize_optional_account(cls, data):
        # Older open forms include account="" even when editing an existing
        # recipient. Keep treating that unused creation field as omitted.
        if isinstance(data, dict) and data.get("account") == "":
            return {**data, "account": None}
        return data

    @model_validator(mode="after")
    def validate_company(self):
        from urllib.parse import urlsplit

        self.company_name = self.company_name.strip()
        url = urlsplit(self.landing_url.strip())
        if url.path.rstrip("/") != "/login":
            raise ValueError("推广地址必须为用户端/login路径")
        if (
            not self.company_name
            or url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError("请填写公司名称及不含查询参数的用户端登录页 http(s) 地址")
        self.landing_url = self.landing_url.strip().rstrip("/")
        return self


def serialize_company(row):
    from urllib.parse import quote

    data = dict(row.config_value)
    invite_code = data.get("invite_code") or data["code"]
    return {
        **data,
        "enabled": row.status == 1,
        "promotion_url": data["landing_url"].rstrip("/")
        + "/"
        + quote(invite_code, safe=""),
        "invite_code": invite_code,
        "account": User.objects.filter(id=data["recipient_user_id"]).values_list("account", flat=True).first() or "",
        "user_count": UserProfile.objects.filter(
            metadata__referral__channel_code=data["code"]
        ).count(),
    }


@router.get("/membership/companies")
@admin_db_connection
@consistent_billing_read
def list_referral_companies(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        COMPANY_PREFIX,
    )

    return success_response(
        {
            "items": [
                serialize_company(row)
                for row in SystemConfig.objects.filter(
                    config_key__startswith=COMPANY_PREFIX
                ).order_by("-id")
            ]
        },
        "查询成功",
    )


@router.post("/membership/companies")
@admin_db_connection
def create_referral_company(
    body: ReferralCompanyInput, admin: AdminIdentity = ADMIN_REQUIRED
):
    if body.recipient_user_id is None:
        # The public admin create action no longer needs an internal user ID.
        # Provisioning creates the dedicated ordinary account and returns the
        # one-time credentials to the caller.
        return provision_channel_account.__wrapped__(
            ChannelProvisionInput(
                account=body.account,
                company_name=body.company_name,
                landing_url=body.landing_url,
                enabled=body.enabled,
            ),
            admin,
        )
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        COMPANY_PREFIX,
        generate_company_invite_code,
    )

    if not User.objects.filter(id=body.recipient_user_id, status=1).exists():
        raise BusinessException("渠道收款归属账户不存在或已禁用", status_code=422)
    with transaction.atomic():
        code = generate_company_invite_code()
        row = SystemConfig.objects.create(
            config_key=COMPANY_PREFIX + code,
            config_value={
                "code": code,
                "invite_code": code,
                "company_name": body.company_name,
                "recipient_user_id": body.recipient_user_id,
                "landing_url": body.landing_url,
                "revision": 1,
            },
            status=1 if body.enabled else 2,
            is_public=False,
            description=f"推广公司：{body.company_name}",
        )
        audit(admin, "referral.company.create", code, None, row.config_value)
    return success_response(serialize_company(row), "公司类别、推广链接已创建")


class ReferralCompanyUpdate(ReferralCompanyInput):
    revision: int = Field(ge=1)


@router.get("/membership/companies/{code}/users")
@admin_db_connection
@consistent_billing_read
def list_referral_users(
    code: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    from applications.hidata_backend.hidata_manage_backend.src.service.referral_report_service import (
        list_company_users,
    )

    return success_response(list_company_users(code, offset, limit), "查询成功")


@router.get("/membership/companies/{code}/users/{user_id}/orders")
@admin_db_connection
@consistent_billing_read
def list_referral_user_orders(
    code: str,
    user_id: int,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    from applications.hidata_backend.hidata_manage_backend.src.service.referral_report_service import (
        list_company_user_orders,
    )

    return success_response(
        list_company_user_orders(code, user_id, offset, limit), "查询成功"
    )


@router.put("/membership/companies/{code}")
@admin_db_connection
def update_referral_company(
    code: str, body: ReferralCompanyUpdate, admin: AdminIdentity = ADMIN_REQUIRED
):
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        COMPANY_PREFIX,
    )

    if body.recipient_user_id is None or not User.objects.filter(id=body.recipient_user_id, status=1).exists():
        raise BusinessException("渠道收款归属账户不存在或已禁用", status_code=422)
    with transaction.atomic():
        row = (
            SystemConfig.objects.select_for_update()
            .filter(config_key=COMPANY_PREFIX + code)
            .first()
        )
        if not row:
            raise BusinessException("公司不存在", status_code=404)
        before = {**row.config_value, "enabled": row.status == 1}
        if row.config_value["revision"] != body.revision:
            raise BusinessException("公司已被修改，请刷新后重试", status_code=409)
        row.config_value = {
            **row.config_value,
            "code": code,
            "company_name": body.company_name,
            "recipient_user_id": body.recipient_user_id,
            "landing_url": body.landing_url,
            "revision": body.revision + 1,
        }
        row.status = 1 if body.enabled else 2
        row.save(update_fields=["config_value", "status", "updated_at"])
        audit(
            admin,
            "referral.company.update",
            code,
            before,
            {**row.config_value, "enabled": body.enabled},
        )
    return success_response(serialize_company(row), "公司已更新；历史订单分成归属不变")


class CommissionPolicyInput(BaseModel):
    revision: int = Field(ge=0)
    rates: dict[str, Decimal]

    @model_validator(mode="after")
    def validate_rates(self):
        from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
            DEFAULT_RATES,
        )

        if set(self.rates) != set(DEFAULT_RATES) or any(
            not rate.is_finite() or not 0 <= rate <= 100 for rate in self.rates.values()
        ):
            raise ValueError("请填写六种套餐的分成比例，范围为 0 至 100%")
        return self


@router.get("/membership/commission-policy")
@admin_db_connection
@consistent_billing_read
def get_commission_policy(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        read_policy,
    )

    return success_response(read_policy(), "查询成功")


@router.put("/membership/commission-policy")
@admin_db_connection
def save_commission_policy(
    body: CommissionPolicyInput, admin: AdminIdentity = ADMIN_REQUIRED
):
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        DEFAULT_RATES,
        POLICY_KEY,
    )

    with transaction.atomic():
        row, _ = SystemConfig.objects.get_or_create(
            config_key=POLICY_KEY,
            defaults={
                "config_value": {"revision": 0, "rates": DEFAULT_RATES},
                "is_public": False,
                "status": 1,
            },
        )
        row = SystemConfig.objects.select_for_update().get(id=row.id)
        before = row.config_value
        if before["revision"] != body.revision:
            raise BusinessException(
                "比例已被其他管理员修改，请刷新后重试", status_code=409
            )
        row.config_value = {
            "revision": body.revision + 1,
            "rates": {key: str(value) for key, value in body.rates.items()},
        }
        row.save(update_fields=["config_value", "updated_at"])
        audit(admin, "referral.policy.update", POLICY_KEY, before, row.config_value)
    return success_response(row.config_value, "新比例已生效，已创建订单保留原比例")


@router.get("/membership/commissions")
@admin_db_connection
@consistent_billing_read
def list_commissions(
    month: str = Query(pattern=r"^\d{4}-\d{2}$"),
    company_code: str = "",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    _admin: AdminIdentity = ADMIN_REQUIRED,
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
    orders = Order.objects.filter(
        paid_at__gte=start,
        paid_at__lt=add_months(start, 1),
        metadata__commission__status__in=["pending", "cancelled"],
    ).order_by("-paid_at", "-id")
    if company_code:
        orders = orders.filter(metadata__commission__company_code=company_code)
    pending = Decimal("0.00")
    cancelled = Decimal("0.00")
    for order in orders.only("metadata", "status").iterator():
        entry = order.metadata["commission"]
        if entry["status"] == "cancelled" or order.status == "refunded":
            cancelled += Decimal(entry["amount"])
        else:
            pending += Decimal(entry["amount"])
    items = []
    for order in orders.select_related("user")[offset : offset + limit]:
        entry = order.metadata["commission"]
        items.append(
            {
                **entry,
                "status": "cancelled"
                if order.status == "refunded"
                else entry["status"],
                "order_no": order.order_no,
                "order_type": order.order_type,
                "user_id": order.user_id,
                "account": order.user.account,
                "paid_at": order.paid_at.isoformat(),
            }
        )
    return success_response(
        {
            "items": items,
            "total": orders.count(),
            "pending_amount": str(pending),
            "cancelled_amount": str(cancelled),
        },
        "查询成功",
    )


class ChannelPasswordInput(BaseModel):
    password: str = Field(min_length=12, max_length=128, repr=False)

    @model_validator(mode="after")
    def validate_password(self):
        import re

        if not self.password:
            return self
        if not all(
            re.search(pattern, self.password)
            for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9\s]")
        ):
            raise ValueError("密码至少12位，必须包含大小写字母、数字和符号")
        return self


class ChannelProvisionInput(ChannelPasswordInput):
    password: str | None = Field(default=None, min_length=12, max_length=128, repr=False)
    account: str | None = Field(default=None, min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    company_name: str = Field(min_length=1, max_length=100)
    landing_url: str = Field(min_length=1, max_length=500)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_landing(self):
        checked = ReferralCompanyInput(
            company_name=self.company_name,
            recipient_user_id=1,
            landing_url=self.landing_url,
            enabled=self.enabled,
        )
        self.company_name, self.landing_url = checked.company_name, checked.landing_url
        return self

    @model_validator(mode="after")
    def normalize_credentials(self):
        # Account/password are optional for the admin UI: omitted values are
        # generated atomically from the company name during provisioning.
        if self.account:
            self.account = self.account.strip()
            from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import ADMIN_ACCOUNTS
            if self.account.casefold() in {account.casefold() for account in ADMIN_ACCOUNTS}:
                raise ValueError("不能使用平台管理员账号创建学校或企业账号")
        if self.password:
            ChannelPasswordInput(password=self.password)
        return self


@router.post("/membership/companies/provision")
@admin_db_connection
def provision_channel_account(
    body: ChannelProvisionInput, admin: AdminIdentity = ADMIN_REQUIRED
):
    from django.db import IntegrityError

    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        UserPointAccount,
    )
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import (
        UserManageService,
    )

    import secrets
    import re
    generated_account = body.account
    generated_password = body.password
    generated_credentials = not generated_account or not generated_password
    if not generated_account:
        base = re.sub(r"[^A-Za-z0-9]+", "", body.company_name)[:24].lower() or "company"
        generated_account = f"{base}_{secrets.token_hex(3)}"
    if not generated_password:
        generated_password = f"Hi{secrets.token_urlsafe(10)}9!"
    # Re-run the strong-password validator for generated values as well.
    ChannelPasswordInput(password=generated_password)
    try:
        with transaction.atomic():
            user = UserManageService.invite_user(
                account=generated_account,
                temporary_password=generated_password,
                admin=admin,
                username=body.company_name,
                email=None,
                role="user",
                initial_points=0,
            )
            UserManageService.reset_user_password(user["id"], generated_password)
            UserPointAccount.objects.get_or_create(
                user_id=user["id"], defaults={"balance": 0, "frozen_balance": 0}
            )
            company = create_referral_company.__wrapped__(
                ReferralCompanyInput(
                    company_name=body.company_name,
                    recipient_user_id=user["id"],
                    landing_url=body.landing_url,
                    enabled=body.enabled,
                ),
                admin,
            )
            audit(
                admin,
                "referral.account.provision",
                str(user["id"]),
                None,
                {
                    "account": generated_account,
                    "company_name": body.company_name,
                    "role": "user",
                },
            )
            payload = dict(company.data)
            if generated_credentials:
                payload["channel_credentials"] = {
                    "account": generated_account,
                    "temporary_password": generated_password,
                    "show_once": True,
                }
            return success_response(payload, "公司专属账号与推广链接已创建")
    except IntegrityError as exc:
        raise BusinessException(
            "账号或公司信息冲突，请刷新后重试", status_code=409
        ) from exc


@router.post("/membership/companies/{code}/reset-password")
@admin_db_connection
def reset_channel_password(
    code: str, body: ChannelPasswordInput, admin: AdminIdentity = ADMIN_REQUIRED
):
    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        COMPANY_PREFIX,
    )
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import (
        UserManageService,
    )

    with transaction.atomic():
        row = (
            SystemConfig.objects.select_for_update()
            .filter(config_key=COMPANY_PREFIX + code)
            .first()
        )
        if row is None:
            raise BusinessException("公司不存在", status_code=404)
        user_id = row.config_value["recipient_user_id"]
        user = (
            User.objects.select_for_update()
            .filter(id=user_id, role="user", status=1)
            .first()
        )
        if user is None:
            raise BusinessException(
                "仅可重置有效普通渠道账户，管理员或停用账户需使用账户管理",
                status_code=422,
            )
        UserManageService.reset_user_password(user_id, body.password)
        if settings.AUTH_SESSIONS_ENABLED:
            from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
                AuthSessionService,
            )

            AuthSessionService.revoke_all(user_id, "admin_channel_password_reset")
        audit(
            admin,
            "referral.account.password_reset",
            code,
            None,
            {"user_id": user_id, "sessions_revoked": settings.AUTH_SESSIONS_ENABLED},
        )
    return success_response(
        {"user_id": user_id}, "渠道密码已重置，请通过安全渠道交付给使用者"
    )
