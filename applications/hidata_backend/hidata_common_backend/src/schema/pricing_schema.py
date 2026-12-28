from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

NonNegativeDecimal = Annotated[Decimal, Field(ge=Decimal("0"))]

PositiveDecimal = Annotated[Decimal, Field(gt=Decimal("0"))]

PositiveInteger = Annotated[int, Field(gt=0)]


class StrictPricingSchema(BaseModel):
    """
    定价Schema公共基类

    禁止出现未定义字段，避免管理后台配置拼写错误
    后仍然被系统静默接受。
    """

    model_config = ConfigDict(extra="forbid")


class GlobalPricingPolicySchema(StrictPricingSchema):
    """
    平台全局定价策略
    """

    version: PositiveInteger = 1

    enabled: bool = True

    point_value_cny: PositiveDecimal

    target_margin_rate: Annotated[Decimal, Field(ge=Decimal("0"), lt=Decimal("1"))]

    usd_cny_rate: PositiveDecimal

    minimum_charge_points: Annotated[int, Field(ge=0)] = 1

    rounding_mode: Literal["ceiling"] = "ceiling"

    settlement_overage_policy: Literal[
        "cap_at_quote",
        "charge_balance_if_available",
    ] = "cap_at_quote"


class FixedPricingRuleSchema(StrictPricingSchema):
    """
    固定价格规则

    适用于：
    - 免费模型
    - 固定价格模型
    - 内部测试模型
    """

    strategy: Literal["fixed"]

    price: NonNegativeDecimal


class ProviderQuotePricingRuleSchema(StrictPricingSchema):
    """Live supplier quote and paid receipt, saved with the accepted task."""

    strategy: Literal["provider_quote"]
    sale_basis: Literal["actual_receipt", "selected_channel_max"] = "actual_receipt"
    channel_costs_cny: dict[str, NonNegativeDecimal] | None = None
    quote_amount_cny: NonNegativeDecimal | None = None
    usd_cny_rate: PositiveDecimal | None = None


class TokenPricingRuleSchema(StrictPricingSchema):
    """
    文本Token计费规则
    """

    strategy: Literal["token"]

    input_per_million: NonNegativeDecimal

    output_per_million: NonNegativeDecimal

    cached_input_per_million: NonNegativeDecimal = Decimal("0")

    cache_write_per_million: NonNegativeDecimal = Decimal("0")

    cache_storage_per_million_hour: NonNegativeDecimal = Decimal("0")

    request_max_output_tokens_field: str = "max_tokens"

    quote_input_tokens_per_character: PositiveDecimal = Decimal("1")

    quote_output_tokens_multiplier: PositiveDecimal = Decimal("1")

    usage_input_tokens_field: str = "prompt_tokens"

    usage_output_tokens_field: str = "completion_tokens"

    usage_cached_tokens_field: str = "cached_tokens"


class ImagePricingRuleSchema(
    StrictPricingSchema
):
    """
    图片生成计费规则

    price_matrix支持：

    1. 固定单价
       default -> default

    2. 仅按分辨率
       resolution -> default

    3. 按质量和分辨率
       quality -> resolution
    """

    strategy: Literal["image"]

    row_parameter: str | None = None

    column_parameter: str | None = None

    default_row: str = "default"

    default_column: str = "default"

    price_matrix: dict[
        str,
        dict[
            str,
            NonNegativeDecimal
        ]
    ]

    request_count_field: str = (
        "max_images"
    )

    usage_count_field: str = (
        "output_count"
    )

    included_input_count: Annotated[
        int,
        Field(ge=0)
    ] = 0

    additional_input_price: (
        NonNegativeDecimal
    ) = Decimal("0")

    # Optional fixed retail points per extra reference, independent of markup.
    # None preserves legacy snapshot pricing.
    additional_input_points: Annotated[int, Field(ge=0)] | None = None

    request_parameter_surcharges: dict[
        str,
        dict[
            str,
            NonNegativeDecimal
        ]
    ] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def validate_price_matrix(self):
        """
        验证默认行和默认列是否存在
        """
        if not self.price_matrix:
            raise ValueError(
                "price_matrix不能为空"
            )

        default_row_prices = (
            self.price_matrix.get(
                self.default_row
            )
        )

        if default_row_prices is None:
            raise ValueError(
                "default_row在price_matrix中不存在"
            )

        if (
                self.default_column
                not in default_row_prices
        ):
            raise ValueError(
                "default_column在默认价格行中不存在"
            )

        for row_name, row_prices in (
                self.price_matrix.items()
        ):
            if not row_prices:
                raise ValueError(
                    f"价格行{row_name}不能为空"
                )

        return self


class VideoPerCallPricingRuleSchema(StrictPricingSchema):
    """One video per accepted generation, priced by requested resolution."""

    strategy: Literal["video_per_call"]
    resolution_parameter: str = "resolution"
    default_resolution: str
    price_per_call: dict[str, NonNegativeDecimal]

    @model_validator(mode="after")
    def validate_default_price(self):
        if self.default_resolution not in self.price_per_call:
            raise ValueError("默认分辨率没有配置按条价格")
        return self


class VideoTokenPricingRuleSchema(StrictPricingSchema):
    """
    视频Token计费规则

    适用于Seedance：
    - 包含视频输入
    - 不包含视频输入
    两种不同Token单价。
    """

    strategy: Literal["video_token"]

    with_video_input_per_million: NonNegativeDecimal

    without_video_input_per_million: NonNegativeDecimal

    # Optional resolution tariffs and quote estimates; old token snapshots keep
    # their scalar prices and existing quote behavior when these maps are empty.
    with_video_input_by_resolution: dict[str, NonNegativeDecimal] = Field(default_factory=dict)
    without_video_input_by_resolution: dict[str, NonNegativeDecimal] = Field(default_factory=dict)
    estimated_tokens_per_second: dict[str, NonNegativeDecimal] = Field(default_factory=dict)
    default_resolution: str = "720p"
    default_duration: int = Field(default=5, ge=1)
    video_input_token_multiplier: NonNegativeDecimal = Decimal("1")

    usage_token_field: str = "total_tokens"

    video_input_roles: list[str] = Field(
        default_factory=lambda: [
            "input_video",
            "reference_video",
        ]
    )


class VideoDurationPricingRuleSchema(
    StrictPricingSchema
):
    """
    视频时长计费规则

    适用于按时长计费的视频模型：
    - 按分辨率选择每秒单价
    - 可配置输入视频是否计费
    - 可配置输出视频是否计费
    - 可配置免费输入图片数量和超量单价
    """

    strategy: Literal["video_duration"]

    # Empty string uses the default tariff for every source resolution.
    resolution_parameter: str = (
        "resolution"
    )

    default_resolution: str

    price_per_second: dict[
        str,
        NonNegativeDecimal
    ]

    # Optional provider reference surcharge; absent in historical snapshots.
    input_price_per_second: dict[str, NonNegativeDecimal] = Field(default_factory=dict)
    reference_video_price_per_second: dict[str, NonNegativeDecimal] = Field(default_factory=dict)
    reference_video_billing: Literal["output", "max_reference_ceil_or_two_thirds_output"] = "output"

    bill_input_duration: bool = False

    # Some video models charge at least one output duration for references.
    minimum_input_duration_matches_output: bool = False

    bill_output_duration: bool = True

    request_duration_field: str = (
        "duration"
    )

    usage_input_duration_field: str = (
        "input_video_duration"
    )

    usage_output_duration_field: str = (
        "output_video_duration"
    )

    included_input_image_count: Annotated[
        int,
        Field(ge=0)
    ] = 0

    additional_input_image_price: (
        NonNegativeDecimal
    ) = Decimal("0")

    usage_input_image_count_field: str = (
        "image_count"
    )

    fallback_output_duration_to_input: bool = (
        False
    )

    input_role_multipliers: dict[
        str,
        PositiveDecimal
    ] = Field(
        default_factory=dict
    )

    request_parameter_multipliers: dict[
        str,
        dict[
            str,
            PositiveDecimal
        ]
    ] = Field(
        default_factory=dict
    )

    multiplier_mode: Literal[
        "maximum",
        "product",
    ] = "product"

    request_parameter_surcharges: dict[
        str,
        dict[
            str,
            NonNegativeDecimal
        ]
    ] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def validate_resolution_price(self):
        """
        验证默认分辨率价格
        """
        if not self.price_per_second:
            raise ValueError(
                "price_per_second不能为空"
            )

        if (
                self.default_resolution
                not in self.price_per_second
        ):
            raise ValueError(
                "默认分辨率没有配置价格"
            )

        if not (
                self.bill_input_duration
                or self.bill_output_duration
        ):
            raise ValueError(
                "输入和输出视频不能同时不计费"
            )

        return self


class CharacterPricingRuleSchema(StrictPricingSchema):
    """
    字符数计费规则

    适用于：
    - TTS语音合成
    - ICL复刻音色合成
    """

    strategy: Literal["character"]

    unit_characters: PositiveInteger = 10000

    price_per_unit: NonNegativeDecimal

    usage_characters_field: str = "text_characters"


PricingRuleSchema = Annotated[
    (
        FixedPricingRuleSchema
        | ProviderQuotePricingRuleSchema
        | TokenPricingRuleSchema
        | ImagePricingRuleSchema
        | VideoTokenPricingRuleSchema
        | VideoPerCallPricingRuleSchema
        | VideoDurationPricingRuleSchema
        | CharacterPricingRuleSchema
    ),
    Field(discriminator="strategy"),
]


class ModelPricingConfigSchema(StrictPricingSchema):
    """
    AI模型定价配置

    quote_rule：
    任务提交时计算预估价格和冻结积分。

    settlement_rule：
    任务成功后根据实际用量结算。
    """

    version: PositiveInteger = 1

    enabled: bool = True

    currency: Literal["CNY", "USD"]

    cost_basis: Literal["list", "effective"] = "list"

    quote_rule: PricingRuleSchema

    settlement_rule: PricingRuleSchema

    provider_price_source: str | None = None

    provider_price_version: str | None = None

    provider_price_snapshot: dict[str, Any] | None = None


def model_pricing_snapshot(config):
    """Keep unchanged provider-quote snapshots readable by pre-video workers."""
    result = config.model_dump(mode="json")
    if result.get("provider_price_snapshot") is None:
        result.pop("provider_price_snapshot", None)
    for name in ("quote_rule", "settlement_rule"):
        rule = result.get(name, {})
        if rule.get("strategy") == "video_token" and not any(rule.get(key) for key in (
            "with_video_input_by_resolution", "without_video_input_by_resolution", "estimated_tokens_per_second"
        )):
            for key in ("with_video_input_by_resolution", "without_video_input_by_resolution",
                "estimated_tokens_per_second", "default_resolution", "default_duration", "video_input_token_multiplier"):
                rule.pop(key, None)
        if rule.get("strategy") == "video_duration" and not rule.get("input_price_per_second"):
            rule.pop("input_price_per_second", None)
        if rule.get("strategy") == "provider_quote" and rule.get("sale_basis") == "actual_receipt":
            rule.pop("sale_basis", None)
            if rule.get("channel_costs_cny") is None:
                rule.pop("channel_costs_cny", None)
    return result
