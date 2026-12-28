"""Platform membership tags and PRD package definitions, independent of ACL roles."""

from calendar import monthrange
from copy import deepcopy
from decimal import Decimal
from typing import Literal

from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    UserSubscription,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    UserProfile,
)

MEMBER_LABELS = {
    "none": "未订阅",
    "basic": "基础会员",
    "advanced": "高级会员",
    "team": "团队版",
}
MEMBERSHIP_KEY = "platform_membership"
STORAGE_LIMITS_GB = {"none": 5, "basic": 10, "advanced": 20, "team": 30}
MEMBER_DESCRIPTIONS = {
    "basic": "适合个人轻量创作，用于日常图片生成与短视频尝试。按月领取创作积分，灵活安排使用。",
    "advanced": "适合持续制作内容的创作者，以更充足的积分支持图片与视频的反复打磨和稳定产出。",
    "team": "适合多人内容生产，按席位配置套餐价格与积分额度，便于规划团队的创作预算。",
}


class MembershipTag(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tier: Literal["none", "basic", "advanced", "team"] = "none"
    billing_period: Literal["monthly", "quarterly", "yearly"] | None = "monthly"
    sales_channel: Literal["direct", "channel"] = "direct"
    channel_code: str = Field(default="", max_length=64, pattern=r"^[\w.-]*$")
    channel_name: str = Field(default="", max_length=100)
    seats: int = Field(default=1, ge=1, le=10000)
    expires_at: str | None = None

    @model_validator(mode="after")
    def channel_required(self):
        if self.sales_channel == "channel" and (
            not self.channel_code.strip() or not self.channel_name.strip()
        ):
            raise ValueError("渠道会员必须填写渠道编码和名称")
        if self.expires_at:
            from datetime import datetime

            value = datetime.fromisoformat(self.expires_at)
            if value.tzinfo is None:
                raise ValueError("会员到期时间必须包含时区")
        return self


def add_months(value, months: int):
    month_index = value.year * 12 + value.month - 1 + months
    year, month = divmod(month_index, 12)
    return value.replace(
        year=year, month=month + 1, day=min(value.day, monthrange(year, month + 1)[1])
    )


def membership_for_user(user_id: int) -> dict:
    profile = UserProfile.objects.filter(user_id=user_id).first()
    raw = (profile.metadata or {}).get(MEMBERSHIP_KEY, {}) if profile else {}
    tag = MembershipTag.model_validate(raw).model_dump(mode="json")
    if tag.get("expires_at"):
        from datetime import datetime

        if datetime.fromisoformat(tag["expires_at"]) <= timezone.now():
            tag["tier"] = "none"
    subscription = (
        UserSubscription.objects.select_related("plan")
        .filter(
            user_id=user_id,
            status="active",
            expired_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )
    assigned_at = (
        (profile.metadata or {}).get("membership_tag_updated_at", "") if profile else ""
    )
    renewed_at = (
        (subscription.metadata or {}).get("renewed_at", "") if subscription else ""
    )
    if subscription and (not assigned_at or assigned_at <= renewed_at):
        features = (
            (subscription.metadata or {}).get("membership_features")
            or subscription.plan.features
            or {}
        )
        if features.get("membership_tier") in MEMBER_LABELS:
            period = features.get("billing_period")
            if period is None:
                months = features.get("duration_months")
                period = {1: "monthly", 3: "quarterly", 12: "yearly"}.get(months) if type(months) is int else None
            tag.update(
                tier=features["membership_tier"],
                billing_period=period if period in {"monthly", "quarterly", "yearly"} else None,
                seats=features.get("seats", 1),
                expires_at=subscription.expired_at.isoformat(),
            )
    tag["label"] = MEMBER_LABELS[tag["tier"]]
    tag["settlement_mode"] = (
        "finance" if tag["sales_channel"] == "channel" else "online"
    )
    tag["price_factor"] = "0.7" if tag["sales_channel"] == "channel" else "1"
    tag["storage_limit_gb"] = STORAGE_LIMITS_GB[tag["tier"]]
    return tag


def prd_plans(team_seats: int = 1) -> list[dict]:
    # Explicit table values take precedence over approximate bonus formulas.
    definitions = [
        ("basic", "基础会员", "monthly", "29", 3045),
        ("basic", "基础会员", "quarterly", "79", 8690),
        ("basic", "基础会员", "yearly", "339", 38985),
        ("advanced", "高级会员", "monthly", "129", 13600),
        ("advanced", "高级会员", "quarterly", "379", 41690),
        ("advanced", "高级会员", "yearly", "1539", 176985),
        ("team", "团队版", "monthly", str(199 * team_seats), 20895 * team_seats),
        ("team", "团队版", "quarterly", str(597 * team_seats), 65670 * team_seats),
        ("team", "团队版", "yearly", str(2149 * team_seats), 247135 * team_seats),
    ]
    result = []
    for tier, label, period, amount, total in definitions:
        months = {"monthly": 1, "quarterly": 3, "yearly": 12}[period]
        period_label = {1: "月付", 3: "季付", 12: "年付"}[months]
        result.append(
            {
                "code": f"{tier}-{period}",
                "name": f"{label} · {period_label}",
                "price_amount": Decimal(amount),
                "monthly_points": period_points(total, months, 0),
                "currency": "CNY",
                "status": 1,
                "description": MEMBER_DESCRIPTIONS[tier],
                "features": {
                    "membership_tier": tier,
                    "storage_limit_gb": STORAGE_LIMITS_GB[tier],
                    "billing_period": period,
                    "duration_months": months,
                    "duration_days": {1: 31, 3: 92, 12: 366}[months],
                    "total_points": total,
                    "points_validity": "monthly",
                    "seats": team_seats if tier == "team" else 1,
                    "prd_version": "2026-10-09-v2",
                    "channel_price_factor": "0.7",
                },
            }
        )
    return deepcopy(result)


def period_points(total: int, months: int, index: int) -> int:
    """Distribute integer points exactly, giving remainder points to earlier months."""
    base, remainder = divmod(total, months)
    return base + int(index < remainder)
