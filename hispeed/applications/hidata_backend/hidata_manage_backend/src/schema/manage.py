from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator


def _reject_boolean_points(value: Any) -> Any:
    # Preserve legacy integer strings, but never coerce a JSON flag to a credit.
    if isinstance(value, bool):
        raise ValueError("积分数量须为整数")
    return value


PointAmount = Annotated[int, BeforeValidator(_reject_boolean_points)]

# ---------- 内容管理 ----------


class ContentVisibilitySchema(BaseModel):
    enabled: bool = Field(..., description="true=上架(public)，false=隐藏(private)")


# ---------- 用户管理 ----------


class UserInviteSchema(BaseModel):
    temporary_password: str = Field(..., min_length=8, max_length=128)
    account: str = Field(..., min_length=3, max_length=100)
    username: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=100)
    role: str = Field(default="user", max_length=20)
    initial_points: PointAmount = Field(default=0, ge=0, le=2**63 - 1)

    @field_validator("account")
    @classmethod
    def usable_login(cls, account: str) -> str:
        if account != account.strip() or not account.isprintable():
            raise ValueError("账号不能有首尾空格或控制字符")
        return account


class UserPasswordResetSchema(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


# ---------- 套餐管理 ----------


class PlanSaveSchema(BaseModel):
    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., max_length=100)
    description: str | None = Field(default=None)
    monthly_points: int = Field(default=0, ge=0)
    price_amount: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    currency: str = Field(default="CNY", max_length=10)
    max_concurrent_tasks: int = Field(default=10, ge=0)
    max_tasks_per_day: int | None = Field(default=None, ge=0)
    features: dict[str, Any] | None = Field(default=None)

    @model_validator(mode="after")
    def validate_membership(self):
        features = self.features or {}
        tier = features.get("membership_tier")
        if tier is not None:
            if tier not in {"basic", "advanced", "team"}:
                raise ValueError("会员等级不正确")
            months = features.get("duration_months")
            total = features.get("total_points")
            seats = features.get("seats", 1)
            if isinstance(months, bool) or months not in {1, 3, 12}:
                raise ValueError("会员周期必须为 1、3 或 12 个月")
            if (
                type(total) is not int
                or total < 0
                or type(seats) is not int
                or not 1 <= seats <= 10000
            ):
                raise ValueError("会员总积分或席位配置不正确")
            if (
                features.get("points_validity") != "monthly"
                or self.monthly_points != (total + months - 1) // months
            ):
                raise ValueError("会员必须按月发放，首月积分应与周期总积分对应")
        return self


# ---------- 积分管理 ----------


class PointAdjustSchema(BaseModel):
    account: str = Field(..., min_length=1, max_length=100)
    change_amount: PointAmount = Field(
        ..., description="调整的积分值，正值充值，负值扣减（不能为 0）"
    )
    reason: str = Field(default="管理员调整", max_length=200)

    def validate_amount(self) -> None:
        if self.change_amount == 0:
            raise ValueError("调整积分数值不能为 0")


# ---------- 订单管理 ----------


class OrderRefundSchema(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


# ---------- 系统配置 ----------


class ConfigSaveSchema(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str | None = Field(
        default=None, description="配置值；存入 config_value JSON"
    )


# ---------- AI 服务商管理 ----------


class AiProviderSaveSchema(BaseModel):
    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., max_length=100)
    provider_type: str | None = Field(default=None, max_length=50)
    config: dict[str, Any] | None = Field(default=None)


# ---------- AI 模型管理 ----------


class AiModelSaveSchema(BaseModel):
    provider_code: str | None = Field(default=None, max_length=50)
    code: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., max_length=100)
    model_type: str = Field(..., max_length=50)
    input_types: list[str] | None = Field(default=None)
    output_types: list[str] | None = Field(default=None)
    default_params: dict[str, Any] | None = Field(default=None)
    pricing_config: dict[str, Any] | None = Field(default=None)


# ---------- 前端运行日志 ----------


class ClientLogSchema(BaseModel):
    model_config = ConfigDict(extra="allow")

    timestamp: str | None = Field(default=None, max_length=64)
    level: str = Field(default="info", max_length=20)
    service: str = Field(default="hidata_frontend", max_length=80)
    environment: str = Field(default="development", max_length=40)
    event: str = Field(default="frontend_event", max_length=120)
    request_id: str = Field(default="", max_length=128)
    page_path: str = Field(default="", max_length=512)
    message: str | None = Field(default=None, max_length=1000)


class BackendTraceLogSchema(BaseModel):
    model_config = ConfigDict(extra="allow")

    timestamp: str | None = Field(default=None, max_length=64)
    level: str = Field(default="INFO", max_length=20)
    service: str = Field(default="hidata_backend", max_length=80)
    logger: str = Field(default="hidata.request", max_length=120)
    message: str = Field(default="backend_event", max_length=160)
    request_id: str = Field(default="-", max_length=128)
