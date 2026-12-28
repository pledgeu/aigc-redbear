from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

ProviderPaymentStatus = Literal[
    "pending",
    "processing",
    "success",
    "failed",
    "closed",
]


class PaymentProviderRequestSchema(BaseModel):
    """
    向支付渠道发起支付的统一请求。

    Service负责生成该对象，
    具体支付渠道负责转换成供应商参数。
    """

    model_config = ConfigDict(extra="forbid")

    channel: str

    payment_no: str

    order_no: str

    subject: str

    amount: Decimal = Field(..., gt=0)

    currency: str = Field(default="CNY", min_length=3, max_length=10)

    expired_at: AwareDatetime

    notify_url: str | None = None

    return_url: str | None = None

    metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict)

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: str) -> str:
        value = value.strip().lower()

        if not value:
            raise ValueError("支付渠道不能为空")

        return value

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        value = value.strip().upper()

        if not value:
            raise ValueError("支付币种不能为空")

        return value


class PaymentProviderResponseSchema(BaseModel):
    """
    支付渠道统一响应。

    client_payload由前端用于唤起支付，
    provider_metadata保存渠道扩展信息。
    """

    model_config = ConfigDict(extra="forbid")

    channel: str

    status: ProviderPaymentStatus = "pending"

    provider_request_id: str | None = None

    third_party_trade_no: str | None = None

    client_payload: dict[
        str,
        Any,
    ] = Field(default_factory=dict)

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict)


class PaymentProviderQueryResponseSchema(BaseModel):
    """
    Payment gateway query response after provider-side verification.
    """

    model_config = ConfigDict(extra="forbid")

    channel: str

    payment_no: str

    status: ProviderPaymentStatus

    third_party_trade_no: str | None = None

    amount: Decimal | None = Field(default=None, gt=0)

    currency: str = Field(default="CNY", min_length=3, max_length=10)

    paid_at: AwareDatetime | None = None

    provider_request_id: str | None = None

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict)

    @field_validator("channel", "payment_no")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Payment query fields cannot be empty")

        return value

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("currency")
    @classmethod
    def validate_query_currency(cls, value: str) -> str:
        return value.strip().upper()


class PaymentChannelConfigStatusSchema(BaseModel):
    """
    Public-safe payment channel configuration status.
    """

    channel: str

    enabled: bool

    ready: bool

    mode: str

    missing: list[str] = Field(default_factory=list)


class PaymentConfigStatusResponseSchema(BaseModel):
    membership_schedule_supported: bool = True
    """
    Public-safe payment configuration status for diagnostics.
    """

    environment: str

    mock_enabled: bool

    sandbox_enabled: bool

    channels: list[PaymentChannelConfigStatusSchema]


class PaymentSafetyCapabilitySchema(BaseModel):
    """
    Public-safe payment safety capability flag.
    """

    name: str

    enabled: bool

    description: str


class PaymentSafetyStatusResponseSchema(BaseModel):
    """
    Public-safe settlement and callback safety diagnostics.
    """

    environment: str

    production_strict: bool

    capabilities: list[PaymentSafetyCapabilitySchema]


class PaymentCallbackProbeResponseSchema(BaseModel):
    """
    Public-safe payment callback routing probe.

    This endpoint is intentionally read-only. It lets deployment operators verify
    that a public notify URL reaches Common Backend before provider callbacks are
    relied on for settlement.
    """

    channel: str

    environment: str

    reachable: bool

    expected_callback_method: str

    callback_path: str

    configured_notify_url: str | None = None

    message: str


class PaymentAlipayPreflightResponseSchema(BaseModel):
    """
    Public-safe Alipay gateway preflight diagnostics.
    """

    channel: str

    environment: str

    enabled: bool

    ready: bool

    mode: str

    gateway_url: str | None = None

    request_method: str

    alipay_method: str | None = None

    product_code: str | None = None

    notify_url: str | None = None

    return_url: str | None = None

    callback_url_publicly_reachable: bool

    supports_one_cent_test: bool

    required_config: list[str]

    missing: list[str]

    request_parameter_names: list[str]

    biz_content_fields: list[str]

    errors: list[str] = Field(default_factory=list)

    warnings: list[str] = Field(default_factory=list)


class PaymentWechatPayPreflightResponseSchema(BaseModel):
    """
    Public-safe WeChat Pay Native preflight diagnostics.
    """

    channel: str

    environment: str

    enabled: bool

    ready: bool

    mode: str

    gateway_url: str | None = None

    notify_url: str | None = None

    callback_url_publicly_reachable: bool

    trade_type: str | None = None

    supports_one_cent_test: bool

    api_v3_key_expected_bytes: int

    api_v3_key_actual_bytes: int | None = None

    required_config: list[str]

    missing: list[str]

    request_endpoint: str

    request_parameter_names: list[str]

    notification_header_names: list[str]

    errors: list[str] = Field(default_factory=list)

    warnings: list[str] = Field(default_factory=list)


class PaymentSuccessNotificationSchema(BaseModel):
    """
    支付渠道验签后的统一成功通知。

    原始支付宝、微信或其他渠道回调，
    必须先由各自适配器完成验签，
    再转换成该对象交给PaymentService结算。
    """

    model_config = ConfigDict(extra="forbid")

    channel: str

    payment_no: str

    third_party_trade_no: str

    amount: Decimal = Field(..., gt=0)

    currency: str = Field(default="CNY", min_length=3, max_length=10)

    paid_at: AwareDatetime | None = None

    provider_request_id: str | None = None

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict)

    @field_validator("channel", "payment_no", "third_party_trade_no")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("支付通知必要字段不能为空")

        return value

    @field_validator("channel")
    @classmethod
    def normalize_channel(cls, value: str) -> str:
        return value.lower()

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        value = value.strip().upper()

        if not value:
            raise ValueError("支付币种不能为空")

        return value


class SandboxPaymentConfirmSchema(BaseModel):
    """
    沙箱支付确认请求。

    payment_no从接口路径获取，
    金额、币种、订单等信息必须从数据库读取，
    客户端只提交沙箱Token。
    """

    model_config = ConfigDict(extra="forbid")

    sandbox_token: str = Field(
        ..., min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"
    )

    @field_validator("sandbox_token", mode="before")
    @classmethod
    def normalize_sandbox_token(cls, value) -> str:
        if not isinstance(value, str):
            raise ValueError("沙箱支付Token格式不正确")

        return value.strip().lower()
