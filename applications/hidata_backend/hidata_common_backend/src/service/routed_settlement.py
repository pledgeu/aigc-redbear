"""Separate the locked selling price from the executing supplier's receipt."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation

from applications.hidata_backend.shared.providers.token6688_video import STABLE_MODELS, STABLE_PROVIDER
from ..schema.pricing_schema import ProviderQuotePricingRuleSchema
from ..utils.exception import BusinessException


def _same_family(family, provider, model):
    # These are the model identities, independent of mutable routing policy.
    from .model_access_service import FAMILY_ROUTES
    return model in FAMILY_ROUTES[family].get(provider, ())


def _money(value):
    try:
        number = Decimal(str(value))
    except (ValueError, InvalidOperation):
        number = None
    if number is None or not number.is_finite() or number < 0:
        raise BusinessException("跨供应商结算金额无效", 502)
    return number


def settle_fixed_route(snapshot, usage, pricing, quoted_point, execution_route, provider_task_id):
    """Only completed same-family switches can settle without the original receipt."""
    rule = pricing.settlement_rule
    if not isinstance(rule, ProviderQuotePricingRuleSchema) or rule.sale_basis != "selected_channel_max":
        return None
    source = snapshot.get("provider") or {}
    model = (snapshot.get("commercial") or {}).get("model_code") or source.get("model_code")
    family = STABLE_MODELS.get(model, {}).get("preferred_family")
    if not family:
        return None  # Includes HappyWan, which has its own settlement contract.
    route = execution_route or {}
    provider = route.get("provider_code")
    actual = usage.get("provider_name")
    if provider in (None, STABLE_PROVIDER) and actual in (None, STABLE_PROVIDER):
        return None  # Same supplier: a valid charge receipt remains mandatory.

    target = route.get("model_code")
    metadata = usage.get("provider_metadata") or {}
    if (not provider or provider != actual or route.get("phase") != "completed"
            or source.get("code", STABLE_PROVIDER) != STABLE_PROVIDER
            or source.get("model_code", model) != model
            or not isinstance(target, str) or not _same_family(family, provider, target)
            or not isinstance(provider_task_id, str) or not provider_task_id.strip()
            or provider_task_id != usage.get("provider_task_id")
            or not isinstance(metadata, dict) or metadata.get("model_code", target) != target
            or str(metadata.get("task_status", "succeeded")).lower() not in {"success", "succeeded", "completed"}):
        raise BusinessException("跨供应商成功回执与执行路由不一致", 502)

    quote = snapshot.get("quote_result") or {}
    lock = snapshot.get("locked_quote") or {}
    basis = rule.quote_amount_cny
    if (pricing.currency != "CNY" or basis is None or not rule.channel_costs_cny
            or max(rule.channel_costs_cny.values()) != basis
            or _money(quote.get("provider_cost_cny")) != basis
            or type(quoted_point) is not int or quoted_point < 0
            or type(quote.get("point")) is not int or quote["point"] != quoted_point
            or lock.get("quoted_point", quoted_point) != quoted_point):
        raise BusinessException("跨供应商结算缺少一致的原始报价和冻结积分", 500)
    sale = _money(quote.get("sale_amount_cny"))

    # A duration or token count is not a debit. Never substitute the original
    # supplier's estimated cost or infer a zero-cost generation.
    receipt = usage.get("usage")
    if not isinstance(receipt, dict):
        receipt = usage
    cost = None
    if receipt.get("provider_cost_cny") is not None:
        cost = _money(receipt["provider_cost_cny"])
    elif receipt.get("provider_cost_usd") is not None and rule.usd_cny_rate is not None:
        cost = _money(receipt["provider_cost_usd"]) * rule.usd_cny_rate

    settled = deepcopy(snapshot)
    settled["settlement_result"] = {
        "execution_provider": provider, "execution_model": target,
        "cost_source": "supplier_receipt" if cost is not None else "missing",
        "pricing_cost_basis_cny": str(basis),
        "provider_cost": str(cost) if cost is not None else None,
        "provider_cost_cny": str(cost) if cost is not None else None,
        "sale_amount_cny": str(sale), "point": quoted_point, "usage": deepcopy(usage),
    }
    from .pricing_service import PricingCalculationResult
    return PricingCalculationResult(point=quoted_point, provider_cost=cost, provider_cost_cny=cost,
                                    sale_amount_cny=sale, pricing_snapshot=settled)
