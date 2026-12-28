"""Azure supplier accounting, independent of customer point settlement."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

CONFIG_KEY = "azure_cost_accounting_v1"
SUCCESS = {"success", "succeeded", "completed", "complete", "done"}
FAILED = {"failed", "cancelled", "canceled", "error"}
TOKEN_PATHS = {
    "text_input": ("input_tokens_details", "text_tokens"),
    "image_input": ("input_tokens_details", "image_tokens"),
    "image_output": ("output_tokens_details", "image_tokens"),
}


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return n if n.is_finite() and n >= 0 else None


def mapping(value):
    return value if isinstance(value, dict) else {}


def day(value):
    if isinstance(value, (date, datetime)):
        return value.date() if isinstance(value, datetime) else value
    return date.fromisoformat(str(value)[:10])


def receipt(task):
    snapshot = mapping(task.get("pricing_snapshot"))
    settled = mapping(snapshot.get("settlement_result"))
    # Prefer the persisted delivery receipt; both fallbacks carry provider usage.
    choices = [mapping(task.get("result_summary")), mapping(settled.get("usage")),
               mapping(task.get("provider_result_snapshot"))]
    choices.append({key: task.get("provider_result_snapshot__" + key)
                    for key in ("provider_name", "model", "usage", "provider_request_id")})
    return next((r for r in choices if r.get("provider_name")), {})


def provider_identity(task):
    identity = mapping(mapping(task.get("pricing_snapshot")).get("provider"))
    result = receipt(task)
    declared = identity.get("code") or task.get("model__provider__code") or ""
    actual = result.get("provider_name")
    execution = mapping(mapping(task.get("pricing_snapshot")).get("settlement_result")).get("execution_provider")
    if execution and actual == execution:
        return actual, actual
    # Preserve the previous attribution rules for historical settlements.
    code = actual if actual and (actual == "azure_openai" or declared == "azure_openai") else declared
    name = "Azure OpenAI" if code == "azure_openai" else (
        code if actual and code != declared else identity.get("name") or task.get("model__provider__name") or code)
    return code, name


def metered_cost(result, incurred_on, config):
    """Return exact USD from a complete receipt, or None; never infer zero usage."""
    if result.get("provider_name") != "azure_openai":
        return None
    rules = [r for r in config.get("tariffs", [])
             if r.get("deployment") == result.get("model")
             and day(r["effective_from"]) <= incurred_on
             and (not r.get("effective_until") or incurred_on < day(r["effective_until"]))]
    if not rules:
        return None
    rule = max(rules, key=lambda r: r["effective_from"])
    usage = mapping(result.get("usage"))
    tokens = {}
    usd = Decimal(0)
    for name, (parent, key) in TOKEN_PATHS.items():
        n = number(mapping(usage.get(parent)).get(key))
        rate = number(mapping(rule.get("usd_per_million")).get(name))
        if n is None or n != n.to_integral_value() or rate is None:
            return None
        tokens[name] = int(n)
        usd += n * rate / Decimal(1_000_000)
    # Cached inputs or text outputs require their own verified tariff.
    cached = number(usage.get("cached_tokens", 0))
    cached_input = number(mapping(usage.get("input_tokens_details")).get("cached_tokens", 0))
    text_output = number(mapping(usage.get("output_tokens_details")).get("text_tokens", 0))
    if cached != 0 or cached_input != 0 or text_output != 0:
        return None
    for key, expected in (("input_tokens", tokens["text_input"] + tokens["image_input"]),
                          ("output_tokens", tokens["image_output"]),
                          ("total_tokens", sum(tokens.values()))):
        if key in usage and number(usage[key]) != expected:
            return None
    month = incurred_on.strftime("%Y-%m")
    invoice = mapping(config.get("invoices")).get(month, {})
    fx = number(invoice.get("usd_cny_rate") or config.get("provisional_usd_cny_rate"))
    if fx is None or fx <= 0:
        return None
    return dict(cost_usd=usd, cost_cny=usd * fx, usd_cny_rate=fx,
                fx_confirmed=bool(invoice), tokens=tokens, tariff_version=rule["version"],
                deployment=result["model"], request_id=result.get("provider_request_id"), month=month)


def external_entries(config, start_date=None, end_date=None):
    seen = set()
    entries = []
    for entry in config.get("external_requests", []):
        rid = entry.get("provider_request_id")
        if not rid or rid in seen:
            raise ValueError("Azure external request IDs must be present and unique")
        seen.add(rid)
        incurred = day(entry["occurred_on"])
        if (start_date and incurred < start_date) or (end_date and incurred > end_date):
            continue
        cost = metered_cost(entry, incurred, config)
        if cost is None:
            raise ValueError("Azure external request has incomplete usage or pricing")
        entries.append({**cost, "occurred_on": incurred.isoformat(),
                        "description": entry.get("description", "外部调用")})
    return entries
