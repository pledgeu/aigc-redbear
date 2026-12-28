from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

OrderType = Literal[
    "plan_purchase",
    "point_recharge",
]

OrderStatus = Literal[
    "pending",
    "paid",
    "cancelled",
    "expired",
    "refunded",
]

PaymentStatus = Literal[
    "pending",
    "processing",
    "success",
    "failed",
    "closed",
    "refunded",
]


class OrderCreateSchema(BaseModel):
    """
    创建套餐购买订单请求。

    订单金额和发放积分不能由前端传入，
    必须由后端根据套餐配置确定。
    """

    model_config = ConfigDict(extra="forbid")

    order_type: OrderType = Field(default="plan_purchase", description="订单类型")
    coupon_id: int | None = Field(default=None, gt=0)
    recharge_package: Literal["standard", "bonus"] = Field(
        default="standard", description="原价充值两年有效；享惠充值1.2倍积分，三个月有效"
    )

    plan_code: str | None = Field(
        default=None, min_length=1, max_length=50, description="需要购买的套餐编码"
    )

    recharge_amount: Decimal | None = Field(
        default=None,
        ge=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        description="积分充值金额，1元兑换100积分",
    )

    @field_validator("plan_code")
    @classmethod
    def validate_plan_code(cls, value: str | None) -> str | None:
        """
        清理并校验套餐编码
        """
        if value is None:
            return None

        value = value.strip()

        if not value:
            raise ValueError("套餐编码不能为空")

        return value

    @model_validator(mode="after")
    def validate_order_payload(self):
        if self.coupon_id and self.order_type != "point_recharge":
            raise ValueError("优惠券仅限购买积分使用")
        if self.order_type == "plan_purchase" and not self.plan_code:
            raise ValueError("购买套餐时必须选择套餐")
        if self.order_type == "point_recharge" and self.recharge_amount is None:
            raise ValueError("积分充值时必须填写充值金额")
        if self.order_type == "point_recharge" and self.plan_code:
            raise ValueError("积分充值不能同时选择套餐")
        return self


class PaymentCreateSchema(BaseModel):
    """
    创建支付请求。

    channel只表示用户选择的支付渠道，
    支付金额始终以订单快照为准。
    """

    model_config = ConfigDict(extra="forbid")

    channel: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description=("支付渠道，例如alipay、wechat_pay"),
    )

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: str) -> str:
        """
        清理并校验支付渠道编码
        """
        value = value.strip().lower()

        if not value:
            raise ValueError("支付渠道不能为空")

        return value


class PaymentResponseSchema(BaseModel):
    """
    支付记录响应
    """

    id: int

    payment_no: str

    channel: str

    amount: Decimal

    currency: str

    status: PaymentStatus

    third_party_trade_no: str | None = None

    failure_code: str | None = None

    failure_message: str | None = None

    paid_at: datetime | None = None

    notified_at: datetime | None = None

    closed_at: datetime | None = None

    refunded_at: datetime | None = None

    created_at: datetime

    updated_at: datetime


class PaymentInitiateResponseSchema(BaseModel):
    """
    发起支付响应。

    client_payload由具体支付渠道生成，
    可以包含支付链接、二维码内容、
    App支付参数或网页支付表单。
    """

    payment: PaymentResponseSchema

    client_payload: dict[
        str,
        Any,
    ] = Field(default_factory=dict)


class OrderListItemSchema(BaseModel):
    """
    用户订单列表项
    """

    id: int

    order_no: str

    order_type: OrderType

    subject: str

    plan_id: int | None = None

    grant_points: int

    amount: Decimal

    currency: str

    status: OrderStatus

    expired_at: datetime | None = None

    paid_at: datetime | None = None

    cancelled_at: datetime | None = None

    refunded_at: datetime | None = None

    created_at: datetime

    updated_at: datetime

    payments: list[PaymentResponseSchema] = Field(default_factory=list)


class OrderDetailResponseSchema(BaseModel):
    """
    用户订单详情
    """

    id: int

    order_no: str

    order_type: OrderType

    subject: str

    plan_id: int | None = None

    grant_points: int

    amount: Decimal

    currency: str

    status: OrderStatus

    product_snapshot: dict[
        str,
        Any,
    ] = Field(default_factory=dict)

    expired_at: datetime | None = None

    paid_at: datetime | None = None

    cancelled_at: datetime | None = None

    refunded_at: datetime | None = None

    created_at: datetime

    updated_at: datetime

    payments: list[PaymentResponseSchema] = Field(default_factory=list)


class OrderPageResponseSchema(BaseModel):
    """
    用户订单分页响应
    """

    items: list[OrderListItemSchema]

    total: int

    offset: int

    limit: int
