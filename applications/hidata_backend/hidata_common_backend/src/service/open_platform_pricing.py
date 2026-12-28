"""HiSpeed sale rules, independent of Canvas tariffs and locked per task."""
from copy import deepcopy
from decimal import Decimal, DecimalException, ROUND_CEILING, localcontext

from pydantic import ValidationError

from ..schema.pricing_schema import GlobalPricingPolicySchema, ModelPricingConfigSchema
from ..utils.exception import BusinessException
from applications.hidata_backend.shared.providers.token6688 import amount, Token6688Error

DEFAULT_MULTIPLIER = "1.5"
SOURCE = "hispeed_cost_multiplier"


def multiplier(snapshot):
    value = snapshot.get("retail_multiplier")
    value = DEFAULT_MULTIPLIER if value is None else value
    try:
        result = Decimal(str(value))
        if isinstance(value, bool) or not result.is_finite() or not Decimal("0.01") <= result <= Decimal("100"):
            raise ValueError()
    except (DecimalException, ValueError, TypeError):
        raise BusinessException("HiSpeed 模型售价倍率配置无效", 503) from None
    return format(result.normalize(), "f")


def public_price(snapshot):
    return {"mode": "cost_multiplier", "multiplier": multiplier(snapshot),
            "source": "model" if snapshot.get("retail_multiplier") is not None else "default",
            "default_multiplier": DEFAULT_MULTIPLIER}


def commercial(multiplier_value, *, require_receipt):
    return {"source": SOURCE, "module": "hispeed",
            "sale": {"mode": "multiplier", "multiplier": multiplier({"retail_multiplier": multiplier_value})},
            "require_cost_receipt": require_receipt}


def sale_price(provider_cost, currency, policy, commercial):
    """Exact decimal cost × the accepted multiplier; round points only once."""
    try:
        cost = amount(provider_cost)
        factor = Decimal(multiplier({"retail_multiplier": commercial["sale"]["multiplier"]}))
        fx = policy.usd_cny_rate if currency == "USD" else Decimal("1")
        if currency not in {"USD", "CNY"}:
            raise ValueError()
        with localcontext() as ctx:
            ctx.prec = max(28, sum(len(x.as_tuple().digits) for x in (cost, factor, fx)) + 8)
            ctx.rounding = ROUND_CEILING
            cost_cny = cost * fx
            sale = cost_cny * factor
            points = (sale / policy.point_value_cny).to_integral_value(rounding=ROUND_CEILING)
        if points > 9223372036854775807:
            raise ValueError()
        return {"provider_cost_cny": cost_cny, "sale_amount_cny": sale, "point": int(points)}
    except (KeyError, TypeError, Token6688Error, DecimalException, ValueError, OverflowError):
        raise BusinessException("HiSpeed 成本或售价超出有效计费范围", 502) from None


def settle(snapshot, usage, service):
    """Prefer a genuine paid receipt; otherwise use the locked provider cost rule.

    Runtime publications require a receipt. Legacy tasks never enter this path.
    Current model/admin settings are deliberately not read during settlement.
    """
    from .pricing_service import PricingCalculationResult
    try:
        policy = GlobalPricingPolicySchema.model_validate(snapshot["policy"])
        config = ModelPricingConfigSchema.model_validate(snapshot["model_pricing"])
        context = dict(snapshot["quote_context"])
        commercial_value = snapshot["commercial"]
    except (KeyError, TypeError, ValidationError):
        raise BusinessException("HiSpeed 任务定价快照不正确", 500) from None
    receipt = usage.get("usage") if isinstance(usage, dict) else None
    if not isinstance(receipt, dict) or "provider_cost_cny" not in receipt:
        receipt = usage if isinstance(usage, dict) else {}
    if "provider_cost_cny" in receipt:
        try:
            cost = amount(receipt["provider_cost_cny"])
        except (Token6688Error, ValueError, TypeError):
            raise BusinessException("HiSpeed 实扣回执金额无效", 502) from None
        currency, cost_source = "CNY", "supplier_receipt"
    else:
        if commercial_value.get("require_cost_receipt"):
            raise BusinessException("HiSpeed 结算缺少有效实扣回执", 502)
        cost = service._calculate_rule_cost(rule=config.settlement_rule, context=context, usage=usage, phase="settlement")
        currency, cost_source = config.currency, "published_rule"
    calculation = sale_price(cost, currency, policy, commercial_value)
    result = deepcopy(snapshot)
    result["settlement_result"] = {"provider_cost": str(cost), "cost_currency": currency,
        "cost_source": cost_source, "provider_cost_cny": str(calculation["provider_cost_cny"]),
        "sale_amount_cny": str(calculation["sale_amount_cny"]), "point": calculation["point"],
        "usage": deepcopy(usage)}
    return PricingCalculationResult(point=calculation["point"], provider_cost=cost,
        provider_cost_cny=calculation["provider_cost_cny"], sale_amount_cny=calculation["sale_amount_cny"],
        pricing_snapshot=result)
