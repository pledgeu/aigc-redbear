from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import model_pricing_snapshot
from copy import deepcopy
from dataclasses import dataclass
from decimal import (
    ROUND_CEILING,
    Decimal,
    DecimalException,
    InvalidOperation,
    localcontext,
)
from typing import Any

from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.mapper.system_mapper import (
    SystemMapper,
)
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
    CharacterPricingRuleSchema,
    FixedPricingRuleSchema,
    ProviderQuotePricingRuleSchema,
    GlobalPricingPolicySchema,
    ImagePricingRuleSchema,
    ModelPricingConfigSchema,
    PricingRuleSchema,
    TokenPricingRuleSchema,
    VideoDurationPricingRuleSchema,
    VideoPerCallPricingRuleSchema,
    VideoTokenPricingRuleSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)


@dataclass(frozen=True)
class PricingCalculationResult:
    """
    定价计算结果
    """

    point: int

    provider_cost: Decimal | None

    provider_cost_cny: Decimal | None

    sale_amount_cny: Decimal

    pricing_snapshot: dict[str, Any]


class PricingService:
    """
    AIGC生成任务定价服务
    """

    GIF_STICKER_POINTS = 40
    GIF_STICKER_MODELS = {"gpt-image-2-6-text-to-image", "gpt-image-2-6-image-edit"}

    GLOBAL_POLICY_KEY = "generation_pricing_policy"

    # 定价策略属于高频读取、低频修改数据。
    # 由于它直接影响用户积分报价，
    # 即使管理后台遗漏主动清理缓存，
    # 最多也只允许缓存60秒。
    GLOBAL_POLICY_CACHE_TTL_SECONDS = 60

    CACHE_VERSION = "v1"

    CACHE_NAMESPACE = "cache:pricing"

    MILLION = Decimal("1000000")

    @staticmethod
    def calculate_quote(
        pricing_config: dict[str, Any],
        params: dict[str, Any],
        input_files: list[dict[str, Any]],
        prompt: str,
        model_code: str | None = None,
        model_type: str | None = None,
        commercial: dict[str, Any] | None = None,
        user_id: int | None = None,
        explicit_params: tuple[str, ...] = (),
    ) -> PricingCalculationResult:
        """
        计算任务提交时报价
        """
        policy = PricingService._load_global_policy()
        from applications.hidata_backend.shared.providers import hispeed
        metadata = (pricing_config or {}).get(hispeed.PROVIDER_CODE)
        hispeed_request = None
        video_meter = None
        from ..utils.open_image_context import publication_pricing
        published_config = publication_pricing(model_code)
        if published_config is not None:
            pricing_config = deepcopy(published_config)

        if model_code and commercial is None:
            from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import (
                commercial_context,
            )

            pricing_config, commercial = commercial_context(
                module="canvas",
                model_code=model_code,
                media_type=model_type or "",
                pricing_config=pricing_config,
            )
        if user_id is not None and model_type == "text" and not input_files and (commercial or {}).get("module") == "canvas":
            from .story_planner_pricing import is_owned_planner

            if is_owned_planner(user_id, params.get("canvas_context"), prompt, model_code):
                commercial = {**commercial, "source": "story_planner", "sale": {"mode": "multiplier", "multiplier": "2"}}
        if published_config is not None:
            # A HiSpeed cost contract must not inherit a Canvas cost override.
            pricing_config = deepcopy(published_config)
        # Admin price previews carry the selected route in the tariff context.
        if model_code is None and (commercial or {}).get("model_code") == hispeed.CODE:
            model_code = hispeed.CODE
        if hispeed.uses_hispeed_catalog() and model_code and model_code.startswith(hispeed.PREFIX):
            from .hispeed_gateway import quote

            if not metadata or hispeed.local_code(metadata["id"]) != model_code:
                raise BusinessException("请先同步模型目录", 503)
            hispeed_request = quote(metadata, params, input_files, prompt, explicit=explicit_params,
                                     point_value_cny=policy.point_value_cny)
            amount = Decimal(hispeed_request["max_points"]) / 100
            if hispeed.REDBEARHUB:
                video_meter = hispeed_request.get("video_meter")
                if video_meter:
                    # Platform prices are already retail. Do not apply margin or a second multiplier.
                    amount = Decimal(video_meter["reservation"]["total_cny"])
                    commercial = {"module": "canvas", "model_code": model_code,
                                  "source": "redbearhub_terminal", "sale": {"mode": "multiplier", "multiplier": "1"}}
                # Keep the standard snapshot shape for old jobs and the accounting views.
                fixed = {"strategy": "fixed", "price": str(amount)}
                pricing_config = {**pricing_config, "quote_rule": fixed, "settlement_rule": fixed}
            else:
                pricing_config = {**pricing_config, "quote_rule": {
                    "strategy": "provider_quote", "quote_amount_cny": str(amount),
                }}
            policy = policy.model_copy(update={"settlement_overage_policy": "cap_at_quote"})
        elif model_code == hispeed.CODE:
            from .hispeed_video_pricing import quoted_config
            pricing_config = quoted_config(params, input_files)
            policy = policy.model_copy(update={"settlement_overage_policy": "cap_at_quote"})
        if model_code == "suno-music":
            from .suno_pricing import quoted_config as suno_quoted_config
            pricing_config = suno_quoted_config(pricing_config, params, input_files, prompt)
        if model_code in {"magi-2", "magi-2-special"}:
            from .magi_pricing import quoted_config
            pricing_config = quoted_config(model_code, pricing_config, params, input_files, prompt, policy.usd_cny_rate)
        from applications.hidata_backend.shared.providers.token6688_video import ALL_MODELS as TOKEN_VIDEO_MODELS, SALE as TOKEN_VIDEO_SALE
        if model_code in TOKEN_VIDEO_MODELS:
            from .token6688_video_pricing import quoted_config
            pricing_config = quoted_config(model_code, pricing_config, params, input_files, prompt, policy.usd_cny_rate)
            commercial = {**(commercial or {}), "sale": deepcopy(TOKEN_VIDEO_SALE)}
        from applications.hidata_backend.shared.providers import happywan
        if model_code == happywan.SOURCE_CODE:
            commercial = {**(commercial or {}), "model_code": model_code, "happywan_cost_config": happywan.pricing()}
        if model_code in happywan.MODEL_CODES:
            from .happywan_pricing import quote as happywan_quote
            pricing_config, commercial = happywan_quote(
                params, input_files, prompt, policy.usd_cny_rate, commercial, code=model_code)
        from ..utils.open_image_context import publication_runtime
        runtime = publication_runtime(model_code)
        if runtime:
            from .open_runtime_service import quoted_config
            pricing_config = quoted_config(runtime, pricing_config, params, input_files, prompt, policy.usd_cny_rate)
        from ..utils.open_image_context import publication_sale
        if publication_sale() is not None:
            from .open_platform_pricing import commercial as hispeed_commercial
            commercial = hispeed_commercial(publication_sale(), require_receipt=bool(runtime))
        model_pricing = PricingService._validate_model_pricing(pricing_config)

        input_video_duration = Decimal("0")
        reference_video_durations = []

        for input_file in input_files:
            if input_file.get("role") not in {
                "input_video",
                "reference_video",
            }:
                continue

            reference_video_durations.append(str(input_file.get("duration") or 0))
            input_video_duration += PricingService._to_non_negative_decimal(
                input_file.get("duration") or 0
            )

        context = {
            "params": deepcopy(params),
            "input_roles": [str(item.get("role", "")) for item in input_files],
            "input_count": len(input_files),
            "input_video_duration": str(input_video_duration),
            "reference_video_durations": reference_video_durations,
            "prompt_characters": len(prompt),
        }

        provider_cost = PricingService._calculate_rule_cost(
            rule=model_pricing.quote_rule, context=context, usage=None, phase="quote"
        )

        calculation = PricingService._calculate_sale_price(
            provider_cost=provider_cost,
            currency=model_pricing.currency,
            policy=policy,
            commercial=commercial,
            context=context,
        )

        if video_meter and calculation["point"] != hispeed_request["max_points"]:
            raise BusinessException("模型积分与冻结报价不匹配", 409)
        sticker_points = (PricingService.GIF_STICKER_POINTS
                          if (commercial or {}).get("module") != "hispeed" and model_code in PricingService.GIF_STICKER_MODELS and params.get("output_format") == "gif"
                          else 0)
        if sticker_points:
            calculation["point"] += sticker_points
            calculation["sale_amount_cny"] += sticker_points * policy.point_value_cny
        from .character_sheet_pricing import POINTS, is_character_sheet
        sheet = (commercial or {}).get("module") != "hispeed" and is_character_sheet(params, input_files, prompt, model_code)
        if sheet:
            calculation.update(point=POINTS, sale_amount_cny=POINTS * policy.point_value_cny)
        if model_code == "dreamkey-seedance-2-5":
            policy = policy.model_copy(update={"settlement_overage_policy": "charge_balance_if_available"})
        snapshot = {
            **({"character_sheet_points": POINTS} if sheet else {}),
            **({hispeed.REQUEST_KEY: hispeed_request} if hispeed_request else {}),
            "gif_sticker_points": sticker_points,
            "policy": policy.model_dump(mode="json"),
            "model_pricing": model_pricing_snapshot(model_pricing),
            "quote_context": context,
            "commercial": deepcopy(commercial or {}),
            "quote_result": {
                "provider_cost": None if video_meter else str(provider_cost),
                "provider_cost_cny": None if video_meter else str(calculation["provider_cost_cny"]),
                "sale_amount_cny": str(calculation["sale_amount_cny"]),
                "point": calculation["point"],
            },
        }

        return PricingCalculationResult(
            point=calculation["point"],
            provider_cost=None if video_meter else provider_cost,
            provider_cost_cny=None if video_meter else calculation["provider_cost_cny"],
            sale_amount_cny=(calculation["sale_amount_cny"]),
            pricing_snapshot=snapshot,
        )

    @staticmethod
    def calculate_settlement(
        pricing_snapshot: dict[str, Any], usage: dict[str, Any], *,
        quoted_point: int | None = None, execution_route: dict | None = None,
        provider_task_id: str | None = None,
    ) -> PricingCalculationResult:
        """
        根据报价快照和供应商实际用量计算最终费用
        """
        from .open_platform_pricing import SOURCE, settle
        if (pricing_snapshot.get("commercial") or {}).get("source") == SOURCE:
            return settle(pricing_snapshot, usage, PricingService)
        try:
            policy = GlobalPricingPolicySchema.model_validate(
                pricing_snapshot["policy"]
            )

            model_pricing = ModelPricingConfigSchema.model_validate(
                pricing_snapshot["model_pricing"]
            )

            context = dict(pricing_snapshot["quote_context"])

        except (
            KeyError,
            TypeError,
            ValidationError,
        ) as exc:
            raise BusinessException(
                message="任务定价快照不正确", status_code=500
            ) from exc

        if (pricing_snapshot.get("commercial") or {}).get("source") == "redbearhub_terminal":
            from applications.shared.redbearhub_video import settle as settle_video

            try:
                request = pricing_snapshot["redbearhub_request"]
                meter = request["video_meter"]
                if (meter["model"] != request["model"] or Decimal(meter["point_value_cny"]) != policy.point_value_cny
                        or (provider_task_id and usage.get("provider_task_id") != provider_task_id)):
                    raise ValueError("视频任务与计费快照不匹配")
                bill = settle_video(meter, usage)
            except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
                raise BusinessException("视频用量待核对，请保留原任务", 502) from exc
            amount = Decimal(bill["total_cny"])
            snapshot = deepcopy(pricing_snapshot)
            snapshot["settlement_result"] = {
                "sale_amount_cny": str(amount), "point": bill["points"], "usage": deepcopy(usage),
                "provider_cost": None, "provider_cost_cny": None, "video_bill": bill,
            }
            return PricingCalculationResult(bill["points"], None, None, amount, snapshot)

        from .routed_settlement import settle_fixed_route
        routed = settle_fixed_route(pricing_snapshot, usage, model_pricing, quoted_point,
                                    execution_route, provider_task_id)
        if routed is not None:
            return routed

        from .happywan_pricing import settlement_context as happywan_settlement_context
        model_pricing, settlement_commercial = happywan_settlement_context(
            pricing_snapshot, usage, model_pricing)
        rule = model_pricing.settlement_rule
        if (pricing_snapshot.get("commercial") or {}).get("source") == "hispeed_supplier_original":
            receipt = usage.get("usage", usage) if isinstance(usage, dict) else None
            if (model_pricing.currency != "CNY" or not isinstance(rule, ProviderQuotePricingRuleSchema)
                    or rule.sale_basis != "actual_receipt" or not isinstance(receipt, dict)
                    or receipt.get("provider_cost_cny") is None):
                raise BusinessException("HiSpeed 原价结算缺少有效人民币实扣回执", 502)
        metering = usage
        if ((pricing_snapshot.get("commercial") or {}).get("source") == "story_planner"
                and isinstance(rule, TokenPricingRuleSchema) and isinstance(usage.get("usage"), dict)
                and not any(path.startswith("usage.") for path in (rule.usage_input_tokens_field,
                            rule.usage_output_tokens_field, rule.usage_cached_tokens_field))):
            metering = usage["usage"]
        provider_cost = PricingService._calculate_rule_cost(
            rule=rule,
            context=context,
            usage=metering,
            phase="settlement",
        )

        fixed_sale_basis = isinstance(rule, ProviderQuotePricingRuleSchema) and rule.sale_basis == "selected_channel_max"
        if fixed_sale_basis and (rule.quote_amount_cny is None or model_pricing.currency != "CNY"):
            raise BusinessException("所选渠道最高成本快照缺失", 500)
        calculation = PricingService._calculate_sale_price(
            provider_cost=rule.quote_amount_cny if fixed_sale_basis else provider_cost,
            currency=model_pricing.currency,
            policy=policy,
            commercial=settlement_commercial,
            context=context,
            usage=usage,
        )

        if fixed_sale_basis:
            # Accounting records the actual receipt; retail stays at the saved maximum.
            calculation["provider_cost_cny"] = provider_cost

        sticker_points = pricing_snapshot.get("gif_sticker_points", 0)
        if sticker_points:
            calculation["point"] += sticker_points
            calculation["sale_amount_cny"] += sticker_points * policy.point_value_cny
        if "character_sheet_points" in pricing_snapshot:
            points = pricing_snapshot["character_sheet_points"]
            calculation.update(point=points, sale_amount_cny=points * policy.point_value_cny)
        new_snapshot = deepcopy(pricing_snapshot)

        new_snapshot["settlement_result"] = {
            **({"pricing_cost_basis_cny": str(rule.quote_amount_cny)} if fixed_sale_basis else {}),
            "provider_cost": str(provider_cost),
            "provider_cost_cny": str(calculation["provider_cost_cny"]),
            "sale_amount_cny": str(calculation["sale_amount_cny"]),
            "point": calculation["point"],
            "usage": deepcopy(usage),
        }

        return PricingCalculationResult(
            point=calculation["point"],
            provider_cost=provider_cost,
            provider_cost_cny=(calculation["provider_cost_cny"]),
            sale_amount_cny=(calculation["sale_amount_cny"]),
            pricing_snapshot=new_snapshot,
        )

    @staticmethod
    def _build_global_policy_cache_key() -> str:
        """
        构建全局定价策略缓存Key
        """
        return (
            f"{PricingService.CACHE_NAMESPACE}:"
            f"global_policy:"
            f"{PricingService.CACHE_VERSION}:"
            f"{PricingService.GLOBAL_POLICY_KEY}"
        )

    @staticmethod
    def _delete_invalid_global_policy_cache(cache_key: str):
        """
        删除结构损坏或已经失效的定价策略缓存。

        删除失败时允许继续回源数据库。
        """
        try:
            redis_util.delete(cache_key)

        except RedisUtilError:
            pass

    @staticmethod
    def _read_global_policy_cache() -> GlobalPricingPolicySchema | None:
        """
        读取并校验全局定价策略缓存。

        Redis不可用时返回None，
        由业务逻辑回源数据库。
        """
        cache_key = PricingService._build_global_policy_cache_key()

        try:
            cached_data = redis_util.get_json(cache_key)

        except RedisUtilError:
            return None

        if cached_data is None:
            return None

        try:
            return GlobalPricingPolicySchema.model_validate(cached_data)

        except (
            ValidationError,
            TypeError,
            ValueError,
        ):
            PricingService._delete_invalid_global_policy_cache(cache_key)

            return None

    @staticmethod
    def _write_global_policy_cache(policy: GlobalPricingPolicySchema):
        """
        写入全局定价策略缓存。

        Redis写入失败不影响正常报价，
        数据库仍然是最终数据源。
        """
        cache_key = PricingService._build_global_policy_cache_key()

        try:
            redis_util.set_json(
                key=cache_key,
                value=policy.model_dump(mode="json"),
                ttl_seconds=(PricingService.GLOBAL_POLICY_CACHE_TTL_SECONDS),
            )

        except RedisUtilError:
            pass

    @staticmethod
    def clear_global_policy_cache() -> int:
        """
        主动清理全局定价策略缓存。

        后续管理后台新增、修改、启用、
        禁用全局定价策略后必须调用。

        管理操作中的缓存清理异常不静默忽略，
        避免管理后台显示修改成功，
        但用户仍使用旧价格。
        """
        cache_key = PricingService._build_global_policy_cache_key()

        return redis_util.delete(cache_key)

    @staticmethod
    def _load_global_policy() -> GlobalPricingPolicySchema:
        """
        加载并验证全局定价策略。

        查询顺序：
        1. Redis缓存；
        2. 系统配置数据库；
        3. 校验成功后回写Redis。
        """
        policy = PricingService._read_global_policy_cache()

        if policy is None:
            config = SystemMapper.get_active_config_by_key(
                PricingService.GLOBAL_POLICY_KEY
            )

            if not config:
                raise BusinessException(message="平台定价策略不存在", status_code=500)

            try:
                policy = GlobalPricingPolicySchema.model_validate(config.config_value)

            except ValidationError as exc:
                raise BusinessException(
                    message=("平台定价策略配置不正确"), status_code=500
                ) from exc

            if not policy.enabled:
                raise BusinessException(message="平台定价策略未启用", status_code=503)

            PricingService._write_global_policy_cache(policy)

        # 缓存内容也需要进行业务状态检查，
        # 不能只依赖Pydantic结构校验。
        if not policy.enabled:
            raise BusinessException(message="平台定价策略未启用", status_code=503)

        return policy

    @staticmethod
    def _validate_model_pricing(
        pricing_config: dict[str, Any],
    ) -> ModelPricingConfigSchema:
        """
        验证模型定价配置
        """
        try:
            model_pricing = ModelPricingConfigSchema.model_validate(pricing_config)

        except ValidationError as exc:
            raise BusinessException(
                message="模型定价配置不正确", status_code=500
            ) from exc

        if not model_pricing.enabled:
            raise BusinessException(message="当前模型定价未启用", status_code=503)

        return model_pricing

    @staticmethod
    def _calculate_rule_cost(
        rule: PricingRuleSchema,
        context: dict[str, Any],
        usage: dict[str, Any] | None,
        phase: str,
    ) -> Decimal:
        """
        根据计费策略计算供应商成本
        """
        if isinstance(rule, FixedPricingRuleSchema):
            return rule.price

        if isinstance(rule, ProviderQuotePricingRuleSchema):
            if phase == "quote":
                if rule.quote_amount_cny is None:
                    raise BusinessException("当前模型需要服务商实时估价", 503)
                return rule.quote_amount_cny
            from applications.hidata_backend.shared.providers.token6688 import amount, Token6688Error
            try:
                receipt = (usage or {}).get("usage")
                if not isinstance(receipt, dict):
                    receipt = usage or {}
                if receipt.get("provider_cost_cny") is not None:
                    return amount(receipt["provider_cost_cny"])
                if rule.usd_cny_rate is None:
                    raise Token6688Error("缺少提交时的结算汇率", 502)
                return amount(receipt.get("provider_cost_usd")) * rule.usd_cny_rate
            except Token6688Error as exc:
                raise BusinessException(str(exc), 502) from exc

        if isinstance(rule, VideoPerCallPricingRuleSchema):
            resolution = context["params"].get(rule.resolution_parameter) or rule.default_resolution
            price = rule.price_per_call.get(str(resolution))
            if price is None:
                raise BusinessException(message="当前分辨率未配置按条价格", status_code=422)
            # Duration, reference count and upstream token usage never multiply a call.
            return price

        if isinstance(rule, TokenPricingRuleSchema):
            return PricingService._calculate_token_cost(
                rule=rule, context=context, usage=usage, phase=phase
            )

        if isinstance(rule, ImagePricingRuleSchema):
            return PricingService._calculate_image_cost(
                rule=rule, context=context, usage=usage, phase=phase
            )

        if isinstance(rule, VideoTokenPricingRuleSchema):
            return PricingService._calculate_video_token_cost(
                rule=rule, context=context, usage=usage, phase=phase
            )

        if isinstance(rule, VideoDurationPricingRuleSchema):
            return PricingService._calculate_video_duration_cost(
                rule=rule, context=context, usage=usage, phase=phase
            )

        if isinstance(rule, CharacterPricingRuleSchema):
            return PricingService._calculate_character_cost(
                rule=rule, context=context, usage=usage, phase=phase
            )

        raise BusinessException(message="暂不支持当前模型定价策略", status_code=500)

    @staticmethod
    def _calculate_token_cost(
        rule: TokenPricingRuleSchema,
        context: dict[str, Any],
        usage: dict[str, Any] | None,
        phase: str,
    ) -> Decimal:
        """
        计算文本Token成本
        """
        params = context["params"]

        if phase == "quote":
            input_tokens = (
                Decimal(context["prompt_characters"])
                * rule.quote_input_tokens_per_character
            )

            output_tokens = (
                PricingService._to_non_negative_decimal(
                    params.get(rule.request_max_output_tokens_field, 0)
                )
                * rule.quote_output_tokens_multiplier
            )

            cached_tokens = Decimal("0")
            cache_write_tokens = Decimal("0")
            cache_storage_token_hours = Decimal("0")

        else:
            usage = usage or {}

            input_tokens = PricingService._read_decimal(
                usage, rule.usage_input_tokens_field
            )

            output_tokens = PricingService._read_decimal(
                usage, rule.usage_output_tokens_field
            )

            cached_tokens = PricingService._read_decimal(
                usage, rule.usage_cached_tokens_field
            )

            cache_write_tokens = PricingService._read_decimal(
                usage, "cache_write_tokens"
            )

            cache_storage_token_hours = PricingService._read_decimal(
                usage, "cache_storage_token_hours"
            )

        normal_input_tokens = max(input_tokens - cached_tokens, Decimal("0"))

        return (
            normal_input_tokens * rule.input_per_million / PricingService.MILLION
            + output_tokens * rule.output_per_million / PricingService.MILLION
            + cached_tokens * rule.cached_input_per_million / PricingService.MILLION
            + cache_write_tokens * rule.cache_write_per_million / PricingService.MILLION
            + cache_storage_token_hours
            * rule.cache_storage_per_million_hour
            / PricingService.MILLION
        )

    @staticmethod
    def _calculate_image_cost(
            rule: ImagePricingRuleSchema,
            context: dict[str, Any],
            usage: dict[str, Any] | None,
            phase: str
    ) -> Decimal:
        """
        计算图片生成成本
        """
        params = context["params"]

        row_value = (
            params.get(rule.row_parameter)
            if rule.row_parameter
            else None
        )
        row_name = (
            str(row_value).strip()
            if row_value is not None
            and str(row_value).strip()
            else rule.default_row
        )

        column_value = (
            params.get(rule.column_parameter)
            if rule.column_parameter
            else None
        )
        column_name = (
            str(column_value).strip()
            if column_value is not None
            and str(column_value).strip()
            else rule.default_column
        )

        row_prices = (
            rule.price_matrix.get(row_name)
        )

        if not row_prices:
            raise BusinessException(
                message=(
                    f"图片定价缺少参数"
                    f"{row_name}对应价格"
                ),
                status_code=500
            )

        unit_price = row_prices.get(
            column_name
        )

        if unit_price is None:
            raise BusinessException(
                message=(
                    f"图片定价缺少参数"
                    f"{column_name}对应价格"
                ),
                status_code=500
            )

        if phase == "quote":
            count = (
                PricingService
                ._to_non_negative_decimal(
                    params.get(
                        rule.request_count_field,
                        1
                    )
                )
            )

        else:
            count = (
                PricingService
                ._read_decimal(
                    usage or {},
                    rule.usage_count_field,
                    default=1
                )
            )

        additional_input_count = max(
            int(context["input_count"])
            - rule.included_input_count,
            0
        )

        request_surcharge = Decimal("0")

        for (
                field_path,
                surcharge_prices,
        ) in (
                rule
                        .request_parameter_surcharges
                        .items()
        ):
            parameter_value = (
                PricingService
                ._read_value(
                    source=params,
                    field_path=field_path,
                    default=None
                )
            )

            parameter_key = (
                PricingService
                ._normalize_parameter_value(
                    parameter_value
                )
            )

            request_surcharge += (
                surcharge_prices.get(
                    parameter_key,
                    Decimal("0")
                )
            )

        return (
                unit_price * count
                + rule.additional_input_price
                * Decimal(
            additional_input_count
        )
                + request_surcharge
        )

    @staticmethod
    def _calculate_video_token_cost(
        rule: VideoTokenPricingRuleSchema,
        context: dict[str, Any],
        usage: dict[str, Any] | None,
        phase: str,
    ) -> Decimal:
        """
        计算视频Token成本
        """
        if phase == "quote":
            token_count = PricingService._to_non_negative_decimal(
                context["params"].get(rule.usage_token_field, 0)
            )

        else:
            token_count = PricingService._read_decimal(
                usage or {}, rule.usage_token_field
            )

        contains_video = any(
            role in rule.video_input_roles for role in context["input_roles"]
        )

        unit_price = (
            rule.with_video_input_per_million
            if contains_video
            else (rule.without_video_input_per_million)
        )

        resolution = str(context["params"].get("resolution") or rule.default_resolution).lower()
        rates = rule.with_video_input_by_resolution if contains_video else rule.without_video_input_by_resolution
        if rates:
            if resolution not in rates:
                raise BusinessException(message="当前分辨率没有视频Token价格", status_code=422)
            unit_price = rates[resolution]
        if phase == "quote" and rule.estimated_tokens_per_second:
            if resolution not in rule.estimated_tokens_per_second:
                raise BusinessException(message="当前分辨率没有Token报价估算", status_code=422)
            duration = PricingService._to_non_negative_decimal(
                context["params"].get("duration", rule.default_duration)
            )
            token_count = rule.estimated_tokens_per_second[resolution] * duration
            if contains_video:
                token_count *= rule.video_input_token_multiplier

        return token_count * unit_price / PricingService.MILLION

    @staticmethod
    def _calculate_video_duration_cost(
            rule: VideoDurationPricingRuleSchema,
            context: dict[str, Any],
            usage: dict[str, Any] | None,
            phase: str
    ) -> Decimal:
        """
        计算视频时长成本
        """
        params = context["params"]

        resolution = str(
            params.get(
                rule.resolution_parameter,
                rule.default_resolution
            ) if rule.resolution_parameter else rule.default_resolution
        )

        has_video_input = any(
            role in {"input_video", "reference_video"}
            for role in context.get("input_roles", [])
        )
        prices = rule.price_per_second
        unit_price = prices.get(
            f"{resolution}_with_video_input", prices.get(resolution)
        ) if has_video_input else prices.get(resolution)

        if unit_price is None:
            raise BusinessException(
                message=(
                    f"视频定价缺少"
                    f"{resolution}价格"
                ),
                status_code=500
            )

        input_duration = Decimal("0")
        output_duration = Decimal("0")
        input_image_count = Decimal("0")

        if phase == "quote":
            if (
                    rule.bill_input_duration
                    or rule
                    .fallback_output_duration_to_input
            ):
                input_duration = (
                    PricingService
                    ._to_non_negative_decimal(
                        context.get(
                            "input_video_duration",
                            0
                        )
                    )
                )

            if rule.bill_output_duration:
                requested_duration = (
                    params.get(
                        rule.request_duration_field
                    )
                )

                # 视频编辑未指定输出时长时，
                # 默认输出时长与输入视频一致。
                if (
                        requested_duration is None
                        and rule
                        .fallback_output_duration_to_input
                ):
                    requested_duration = (
                        input_duration
                    )

                output_duration = (
                    PricingService
                    ._to_non_negative_decimal(
                        requested_duration or 0
                    )
                )

            input_image_count = Decimal(
                sum(
                    role in {
                        "reference_image",
                        "first_frame",
                        "last_frame",
                    }
                    for role in context.get(
                        "input_roles",
                        [],
                    )
                )
            )

        else:
            usage = usage or {}

            if (
                    rule.bill_input_duration
                    or rule
                    .fallback_output_duration_to_input
            ):
                input_duration = (
                    PricingService
                    ._read_decimal(
                        usage,
                        rule
                        .usage_input_duration_field
                    )
                )

            if rule.bill_output_duration:
                output_duration = (
                    PricingService
                    ._read_decimal(
                        usage,
                        rule
                        .usage_output_duration_field
                    )
                )

                if (
                        output_duration <= 0
                        and rule
                        .fallback_output_duration_to_input
                ):
                    output_duration = input_duration

            input_image_count = (
                PricingService
                ._read_decimal(
                    usage,
                    rule
                    .usage_input_image_count_field
                )
            )

        status_code = (
            400
            if phase == "quote"
            else 500
        )
        has_video_input = any(
            role in {
                "input_video",
                "reference_video",
            }
            for role in context.get(
                "input_roles",
                [],
            )
        )

        if (
                rule.bill_input_duration
                and has_video_input
                and input_duration <= 0
        ):
            raise BusinessException(
                message=(
                    "输入视频缺少有效时长信息"
                ),
                status_code=status_code
            )

        if (
                rule.bill_output_duration
                and output_duration <= 0
        ):
            raise BusinessException(
                message=(
                    "输出视频缺少有效时长信息"
                ),
                status_code=status_code
            )

        additional_image_count = max(
            input_image_count
            - Decimal(
                rule.included_input_image_count
            ),
            Decimal("0"),
        )

        matched_multipliers: list[Decimal] = []

        for role in set(
                context.get(
                    "input_roles",
                    [],
                )
        ):
            multiplier = (
                rule
                .input_role_multipliers
                .get(role)
            )

            if multiplier is not None:
                matched_multipliers.append(
                    multiplier
                )

        request_surcharge = Decimal("0")

        for (
                field_path,
                multiplier_values,
        ) in (
                rule
                .request_parameter_multipliers
                .items()
        ):
            parameter_key = (
                PricingService
                ._normalize_parameter_value(
                    PricingService
                    ._read_value(
                        source=params,
                        field_path=field_path,
                        default=None
                    )
                )
            )
            multiplier = (
                multiplier_values.get(
                    parameter_key
                )
            )

            if multiplier is not None:
                matched_multipliers.append(
                    multiplier
                )

        for (
                field_path,
                surcharge_values,
        ) in (
                rule
                .request_parameter_surcharges
                .items()
        ):
            parameter_key = (
                PricingService
                ._normalize_parameter_value(
                    PricingService
                    ._read_value(
                        source=params,
                        field_path=field_path,
                        default=None
                    )
                )
            )
            request_surcharge += (
                surcharge_values.get(
                    parameter_key,
                    Decimal("0")
                )
            )

        duration_multiplier = Decimal("1")

        if matched_multipliers:
            if rule.multiplier_mode == "maximum":
                duration_multiplier = max(
                    matched_multipliers
                )
            else:
                for multiplier in (
                        matched_multipliers
                ):
                    duration_multiplier *= multiplier

        if rule.minimum_input_duration_matches_output and has_video_input:
            input_duration = max(input_duration, output_duration)

        reference_surcharge = Decimal("0")
        if has_video_input and rule.reference_video_price_per_second:
            seconds = output_duration
            if rule.reference_video_billing == "max_reference_ceil_or_two_thirds_output":
                durations = context.get("reference_video_durations", [])
                if not durations or any(PricingService._to_non_negative_decimal(d) <= 0 for d in durations):
                    raise BusinessException("参考视频缺少有效时长信息", status_code)
                reference_seconds = sum(
                    (PricingService._to_non_negative_decimal(d).quantize(Decimal("0.001")).to_integral_value(rounding=ROUND_CEILING) for d in durations), Decimal("0"))
                seconds = max(reference_seconds, (output_duration * 2 / 3).to_integral_value(rounding=ROUND_CEILING))
            reference_surcharge = seconds * rule.reference_video_price_per_second.get(resolution, Decimal("0"))

        return (
            reference_surcharge
            + (
                (
                    input_duration * rule.input_price_per_second.get(resolution, unit_price)
                    if rule.bill_input_duration
                    else Decimal("0")
                )
                + output_duration * unit_price
            )
            * duration_multiplier
            + additional_image_count
            * rule.additional_input_image_price
            + request_surcharge
        )

    @staticmethod
    def _calculate_character_cost(
        rule: CharacterPricingRuleSchema,
        context: dict[str, Any],
        usage: dict[str, Any] | None,
        phase: str,
    ) -> Decimal:
        """
        计算字符数成本
        """
        if phase == "quote":
            characters = Decimal(context["prompt_characters"])

        else:
            characters = PricingService._read_decimal(
                usage or {},
                rule.usage_characters_field,
                default=(context["prompt_characters"]),
            )

        return characters / Decimal(rule.unit_characters) * rule.price_per_unit

    @staticmethod
    def _calculate_sale_price(
        provider_cost: Decimal,
        currency: str,
        policy: GlobalPricingPolicySchema,
        commercial: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        将供应商成本转换为人民币售价和积分
        """
        from .open_platform_pricing import SOURCE, sale_price
        if (commercial or {}).get("source") == SOURCE:
            return sale_price(provider_cost, currency, policy, commercial)
        provider_cost_cny = provider_cost

        if currency == "USD":
            provider_cost_cny = provider_cost * policy.usd_cny_rate

        if (commercial or {}).get("source") == "redbearhub_terminal":
            points = (provider_cost_cny / policy.point_value_cny).to_integral_value(rounding=ROUND_CEILING)
            return {"provider_cost_cny": provider_cost_cny, "sale_amount_cny": provider_cost_cny, "point": int(points)}

        if (commercial or {}).get("source") == "hispeed_supplier_original":
            from applications.hidata_backend.shared.providers.token6688 import amount, Token6688Error
            try:
                if currency != "CNY":
                    raise ValueError()
                provider_cost_cny = amount(provider_cost_cny)
                # Directed rounding preserves even a tiny excess over a whole
                # point. The global retail minimum/margin does not apply here.
                with localcontext() as context:
                    context.prec = 28
                    context.rounding = ROUND_CEILING
                    multiplier = Decimal(str((commercial or {}).get("sale", {}).get("multiplier", "1")))
                    if not multiplier.is_finite() or not Decimal("0.01") <= multiplier <= Decimal("100"):
                        raise ValueError()
                    context.prec = max(28, len(provider_cost_cny.as_tuple().digits) + len(multiplier.as_tuple().digits) + 2)
                    sale_amount = provider_cost_cny * multiplier
                    points = (sale_amount / policy.point_value_cny).to_integral_value(rounding=ROUND_CEILING)
                if points > 9223372036854775807:
                    raise ValueError()
                return {"provider_cost_cny": provider_cost_cny,
                        "sale_amount_cny": sale_amount, "point": int(points)}
            except (Token6688Error, DecimalException, ValueError, OverflowError) as exc:
                raise BusinessException("HiSpeed 原价金额超出有效计费范围", 502) from exc

        from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import (
            apply_sale_rule,
        )

        configured_sale = apply_sale_rule(
            provider_cost_cny, commercial or {}, context or {}, usage
        )
        if (provider_cost_cny <= 0 and configured_sale is None) or configured_sale == 0:
            return {
                "provider_cost_cny": (Decimal("0")),
                "sale_amount_cny": Decimal("0"),
                "point": 0,
            }

        sale_amount_cny = provider_cost_cny / (Decimal("1") - policy.target_margin_rate)

        if configured_sale is not None:
            sale_amount_cny = configured_sale

        point = int(
            (sale_amount_cny / policy.point_value_cny).to_integral_value(
                rounding=ROUND_CEILING
            )
        )

        point = max(point, policy.minimum_charge_points)

        return {
            "provider_cost_cny": (provider_cost_cny),
            "sale_amount_cny": (sale_amount_cny),
            "point": point,
        }

    @staticmethod
    def _read_value(
        source: dict[str, Any], field_path: str, default: Any = None
    ) -> Any:
        """
        支持通过a.b.c读取嵌套字段
        """
        value: Any = source

        for field_name in field_path.split("."):
            if not isinstance(value, dict):
                return default

            if field_name not in value:
                return default

            value = value[field_name]

        return value

    @staticmethod
    def _normalize_parameter_value(value: Any) -> str:
        """
        将请求参数值转换为附加费配置键
        """
        if isinstance(value, bool):
            return "true" if value else "false"

        if value is None:
            return "null"

        return str(value).strip().lower()

    @staticmethod
    def _read_decimal(
        source: dict[str, Any], field_path: str, default: Any = 0
    ) -> Decimal:
        """
        读取嵌套字段并转换为Decimal
        """
        value = PricingService._read_value(
            source=source, field_path=field_path, default=default
        )

        return PricingService._to_non_negative_decimal(value)

    @staticmethod
    def _to_non_negative_decimal(value: Any) -> Decimal:
        """
        安全转换非负Decimal
        """
        if isinstance(value, bool):
            raise BusinessException(message="计费用量格式不正确", status_code=500)

        try:
            decimal_value = Decimal(str(value))

        except (
            InvalidOperation,
            TypeError,
            ValueError,
        ) as exc:
            raise BusinessException(
                message="计费用量格式不正确", status_code=500
            ) from exc

        if decimal_value < 0:
            raise BusinessException(message="计费用量不能小于0", status_code=500)

        return decimal_value
