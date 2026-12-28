"""Database-backed commercial tariffs; immutable per-task settlement snapshots."""

import hashlib
from copy import deepcopy
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import hispeed, nano_banana_3

MODULES = {"canvas": "画布"}


class SaleRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["multiplier", "fixed"] = "multiplier"
    multiplier: Decimal = Field(
        default=Decimal("2.5"), gt=0, le=1000, allow_inf_nan=False
    )
    billing_unit: Literal["output", "second"] = "output"
    unit_price_cny: Decimal | None = Field(
        default=None, gt=0, le=1000000, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def fixed_price_required(self):
        if self.mode == "fixed" and self.unit_price_cny is None:
            raise ValueError("固定售价必须填写单价")
        return self


class ModuleTariff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(default=0, ge=0)
    sale: SaleRule
    # Optional authoritative provider cost, separate from legacy effective cost.
    cost_config: dict | None = None

    @field_validator("cost_config")
    @classmethod
    def validate_cost(cls, value):
        if value is not None:
            from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
                ModelPricingConfigSchema,
            )

            value = ModelPricingConfigSchema.model_validate(value).model_dump(
                mode="json"
            )
            if not value["enabled"]:
                raise ValueError("成本规则必须启用")
        return value


def tariff_key(module: str, model_code: str) -> str:
    digest = hashlib.sha256(f"{module}:{model_code}".encode()).hexdigest()[:40]
    return f"module_pricing:{digest}"


def read_tariff(module: str, model_code: str) -> ModuleTariff | None:
    # Intentionally no Redis/process cache: committed edits affect the next quote.
    row = SystemConfig.objects.filter(
        config_key=tariff_key(module, model_code), status=1
    ).first()
    return ModuleTariff.model_validate(row.config_value) if row else None


def commercial_context(
    *, module: str, model_code: str, media_type: str, pricing_config: dict
) -> tuple[dict, dict]:
    if model_code in nano_banana_3.CODES and module != "canvas":
        raise BusinessException("Nano Banana 3目前仅在Canvas开放", status_code=422)
    tariff = read_tariff(module, model_code)
    context = {
        "module": module,
        "model_code": model_code,
        "media_type": media_type,
        "source": module if tariff else "global",
    }
    if hispeed.uses_hispeed_catalog() and model_code.startswith(hispeed.PREFIX):
        # Only the upstream quote and receipt determine cost. The canvas
        # tariff can change the retail multiplier, never the provider request.
        config = {k: deepcopy(v) for k, v in pricing_config.items() if k != hispeed.PROVIDER_CODE}
        context["sale"] = deepcopy(hispeed.SALE)
        if tariff and tariff.sale.mode == "multiplier":
            context["revision"] = tariff.revision
            context["sale"]["multiplier"] = str(tariff.sale.multiplier)
        return config, context
    if tariff:
        context.update(
            revision=tariff.revision, sale=tariff.sale.model_dump(mode="json", exclude={"billing_unit"} if tariff.sale.billing_unit == "output" else set())
        )
    else:
        from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import (
            STABLE_MODEL_CODE, STABLE_SALE, A1_MODEL_CODE, A1_SALE, FULL_MODEL_CODE, FULL_SALE, MODEL_CODE, SALE,
        )
        if model_code == "suno-music":
            from applications.hidata_backend.shared.providers.token6688_audio import SALE as SUNO_SALE
            context["sale"] = deepcopy(SUNO_SALE)
        elif model_code in {"magi-2", "magi-2-special"}:
            from applications.hidata_backend.hidata_common_backend.src.config.magi_models import SALE as MAGI_SALE
            context["sale"] = deepcopy(MAGI_SALE)
        elif model_code == STABLE_MODEL_CODE:
            context["sale"] = deepcopy(STABLE_SALE)
        elif model_code == A1_MODEL_CODE:
            context["sale"] = deepcopy(A1_SALE)
        elif model_code == MODEL_CODE:
            context["sale"] = deepcopy(SALE)
        elif model_code == FULL_MODEL_CODE:
            context["sale"] = deepcopy(FULL_SALE)
        elif model_code == "jinchuan-seedance-2-5":
            from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import retail_sale
            context["sale"] = deepcopy(retail_sale(model_code))
    config = deepcopy(
        tariff.cost_config if tariff and tariff.cost_config else pricing_config
    )
    from applications.hidata_backend.shared.providers import happywan
    if model_code in happywan.MODEL_CODES:
        config = happywan.pricing(model_code)
        context["sale"] = deepcopy(happywan.SALE)
    from applications.hidata_backend.shared.providers.token6688_video import ALL_MODELS as TOKEN_VIDEO_MODELS, SALE as TOKEN_VIDEO_SALE
    if model_code in TOKEN_VIDEO_MODELS:
        context["sale"] = deepcopy(TOKEN_VIDEO_SALE)
    if model_code in nano_banana_3.CODES:
        config = nano_banana_3.pricing(model_code)
        context["sale"] = deepcopy(nano_banana_3.SALE)
    from applications.hidata_backend.shared.providers import dreamkey
    if model_code == hispeed.CODE:
        config = hispeed.pricing()
        # HiSpeed already includes its retail markup in the charge receipt.
        context["sale"] = deepcopy(hispeed.SALE)
    if model_code == dreamkey.CODE:
        config = dreamkey.pricing()
        context["sale"] = deepcopy(dreamkey.SALE)
    context["request_duration_field"] = config.get("quote_rule", {}).get("request_duration_field", "duration")
    context["request_count_field"] = config.get("quote_rule", {}).get(
        "request_count_field", "max_images"
    )
    context["usage_count_field"] = config.get("settlement_rule", {}).get(
        "usage_count_field", "output_count"
    )
    return config, context


def apply_sale_rule(
    provider_cost_cny: Decimal,
    commercial: dict,
    context: dict,
    usage: dict | None = None,
) -> Decimal | None:
    if not commercial.get("sale"):
        return None
    rule = SaleRule.model_validate(commercial["sale"])
    if rule.mode == "multiplier":
        return provider_cost_cny * rule.multiplier
    if rule.billing_unit == "second":
        if commercial.get("media_type") != "video":
            raise ValueError("按秒售价仅支持视频")
        seconds = Decimal(str(context.get("params", {}).get(commercial.get("request_duration_field", "duration"), 0)))
        if not seconds.is_finite() or seconds <= 0:
            raise ValueError("按秒售价需要有效的提交时长")
        # Requested duration comes from the immutable quote snapshot at settlement.
        return rule.unit_price_cny * seconds
    # A video is one deliverable; image requests may contain multiple outputs.
    count = 1
    if commercial.get("media_type") == "image":

        def nested(source, field):
            value = source
            for key in field.split("."):
                if not isinstance(value, dict):
                    return None
                value = value.get(key)
            return value

        params = context.get("params", {})
        count = int(
            nested(params, commercial.get("request_count_field", "max_images"))
            or params.get("n")
            or 1
        )
        used = nested(usage, commercial.get("usage_count_field", "output_count"))
        if used is not None:
            count = int(used)
    return rule.unit_price_cny * max(0, count)


def catalog_sale_rule(config: dict, commercial: dict) -> dict:
    """Keep legacy MiniMax estimators compatible; server billing uses exact seconds."""
    sale = commercial["sale"]
    rule = config.get("quote_rule", {})
    if (commercial.get("model_code") == "jinchuan-minimax-h3"
            and sale.get("mode") == "fixed" and sale.get("billing_unit") == "second"
            and config.get("currency", "CNY") == "CNY"
            and rule.get("strategy") == "video_duration"
            and not rule.get("bill_input_duration") and rule.get("bill_output_duration", True)
            and not any(rule.get(key) for key in ("input_role_multipliers", "request_parameter_multipliers", "request_parameter_surcharges"))
            and Decimal(str(rule.get("additional_input_image_price", 0))) == 0):
        rates = {Decimal(str(rate)) for rate in rule.get("price_per_second", {}).values()}
        if len(rates) == 1:
            rate = next(iter(rates))
            if rate.is_finite() and rate > 0:
                return {"mode": "multiplier", "multiplier": str(Decimal(sale["unit_price_cny"]) / rate)}
    return sale


def public_model_pricing(model, module: str):
    """Apply live tariffs after catalog cache reads; never mutate cached objects."""
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
        BusinessException,
    )

    if module not in MODULES:
        raise BusinessException("未知定价模块", status_code=422)
    config, commercial = commercial_context(
        module=module,
        model_code=model.code,
        media_type=model.model_type,
        pricing_config=model.pricing_config,
    )
    if commercial.get("sale"):
        config["sale_rule"] = catalog_sale_rule(config, commercial)
    return model.model_copy(update={"pricing_config": config})
