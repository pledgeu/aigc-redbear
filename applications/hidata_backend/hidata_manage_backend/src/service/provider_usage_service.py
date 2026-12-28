"""Provider usage from settled user points and immutable pricing snapshots."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from applications.hidata_backend.shared.providers import hispeed
from .azure_cost_accounting import (
    CONFIG_KEY, day, external_entries, mapping, metered_cost, number,
    provider_identity, receipt,
)

SUCCESS = {"success", "succeeded", "completed", "complete", "done"}
FAILED = {"failed", "cancelled", "canceled", "error"}


def _amount(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def _cost(snapshot: dict) -> tuple[Decimal | None, str]:
    settled = snapshot.get("settlement_result") or {}
    quoted = snapshot.get("quote_result") or {}
    if isinstance(settled, dict):
        if settled.get("execution_provider"):
            cost = _amount(settled.get("provider_cost_cny"))
            if cost is not None and settled.get("cost_source") == "supplier_receipt":
                return cost, "settled"
            return None, "missing"
        amount = _amount(settled.get("provider_cost_cny"))
        if amount is not None:
            return amount, "estimated" if settled.get("fallback") else "settled"
    if isinstance(quoted, dict):
        amount = _amount(quoted.get("provider_cost_cny"))
        if amount is not None:
            return amount, "estimated"
    return None, "missing"


def summarize_provider_usage(tasks: Iterable[dict], providers: Iterable[dict],
                             accounting: dict | None = None,
                             start_date: date | None = None,
                             end_date: date | None = None) -> dict:
    rows: dict[str, dict] = {}
    accounting = accounting or {}
    months: dict[str, Decimal] = {}
    request_ids: set[str] = set()

    def ensure(code: str, name: str) -> dict:
        if code not in rows:
            rows[code] = dict(
                provider_code=code,
                provider_name=name or code or "未归属服务商",
                task_count=0,
                success_count=0,
                failed_count=0,
                pending_count=0,
                consumed_points=0,
                settled_cost_cny=Decimal(0),
                estimated_cost_cny=Decimal(0),
                missing_cost_tasks=0,
                metered_cost_usd=Decimal(0),
                external_cost_usd=Decimal(0),
                external_request_count=0,
                uncertain_failed_tasks=0,
            )
        return rows[code]

    for provider in providers:
        ensure(provider["code"], provider["name"])
    for task in tasks:
        snapshot = task.get("pricing_snapshot") or {}
        if not isinstance(snapshot, dict):
            snapshot = {}
        code, name = provider_identity(task)
        row = ensure(code, name)
        row["task_count"] += 1
        status = str(task.get("status") or "").lower()
        succeeded = status in SUCCESS
        row[
            "success_count"
            if succeeded
            else "failed_count"
            if status in FAILED
            else "pending_count"
        ] += 1
        # cost_point is the final charge, unlike quoted_point/frozen balances.
        if succeeded:
            row["consumed_points"] += max(0, int(task.get("cost_point") or 0))
        if code == "azure_openai":
            result = receipt(task)
            rid = result.get("provider_request_id")
            cost = metered_cost(result, day(task["created_at"]), accounting) if task.get("created_at") else None
            if cost and rid and rid not in request_ids:
                request_ids.add(rid)
                row["metered_cost_usd"] += cost["cost_usd"]
                kind = "settled" if cost["fx_confirmed"] else "estimated"
                row[f"{kind}_cost_cny"] += cost["cost_cny"]
                months[cost["month"]] = months.get(cost["month"], Decimal(0)) + cost["cost_usd"]
            elif not (cost and rid in request_ids):
                if succeeded or task.get("provider_succeeded_at") or snapshot.get("settlement_result"):
                    row["missing_cost_tasks"] += 1
                elif status in FAILED:
                    row["uncertain_failed_tasks"] += 1
            continue
        # Vendor success can incur cost even if platform delivery later failed.
        if succeeded or task.get("provider_succeeded_at") or snapshot.get("settlement_result"):
            amount, kind = _cost(snapshot)
            if amount is None:
                row["missing_cost_tasks"] += 1
            else:
                row[f"{kind}_cost_cny"] += amount

    included_external = []
    for entry in external_entries(accounting, start_date, end_date):
        if entry["request_id"] in request_ids:
            continue
        request_ids.add(entry["request_id"])
        row = ensure("azure_openai", "Azure OpenAI")
        row["external_request_count"] += 1
        row["external_cost_usd"] += entry["cost_usd"]
        row["metered_cost_usd"] += entry["cost_usd"]
        kind = "settled" if entry["fx_confirmed"] else "estimated"
        row[f"{kind}_cost_cny"] += entry["cost_cny"]
        months[entry["month"]] = months.get(entry["month"], Decimal(0)) + entry["cost_usd"]
        included_external.append({k: str(v) if isinstance(v, Decimal) else v for k, v in entry.items()})

    invoices = []
    for month, invoice in mapping(accounting.get("invoices")).items():
        first = date.fromisoformat(month + "-01")
        last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        if (start_date and start_date > first) or (end_date and end_date < last):
            continue
        usd, fx, tax = (number(invoice.get(k)) for k in ("cost_usd", "usd_cny_rate", "tax_rate"))
        if usd is None or fx is None or tax is None:
            raise ValueError("Incomplete Azure invoice reconciliation settings")
        observed = months.get(month, Decimal(0))
        invoices.append(dict(month=month, invoice_cost_usd=str(usd), metered_cost_usd=str(observed),
                             difference_usd=str(observed - usd), usd_cny_rate=str(fx), tax_rate=str(tax),
                             total_cny=str((usd * fx * (1 + tax)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))))

    totals = {
        key: sum(
            (row[key] for row in rows.values()),
            Decimal(0) if key.endswith(("_cny", "_usd")) else 0,
        )
        for key in (
            "task_count",
            "success_count",
            "failed_count",
            "pending_count",
            "consumed_points",
            "settled_cost_cny",
            "estimated_cost_cny",
            "missing_cost_tasks",
            "metered_cost_usd",
            "external_cost_usd",
            "external_request_count",
            "uncertain_failed_tasks",
        )
    }

    def serialize(row: dict) -> dict:
        result = dict(row)
        result["total_cost_cny"] = (
            result["settled_cost_cny"] + result["estimated_cost_cny"]
        )
        for field in ("settled_cost_cny", "estimated_cost_cny", "total_cost_cny"):
            result[field] = str(
                result[field].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            )
        for field in ("metered_cost_usd", "external_cost_usd"):
            result[field] = str(result[field].quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
        return result

    items = sorted(
        rows.values(), key=lambda row: (-row["consumed_points"], row["provider_code"])
    )
    return {"items": [serialize(row) for row in items], "totals": serialize(totals),
            "azure_accounting": {"external_requests": included_external, "invoices": invoices,
                                 "tariffs": accounting.get("tariffs", []),
                                 "provisional_usd_cny_rate": accounting.get("provisional_usd_cny_rate")}}


class ProviderUsageService:
    @staticmethod
    def report(start_date: date | None = None, end_date: date | None = None) -> dict:
        from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
            AiProvider,
        )
        from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
            GenerateTask,
        )
        from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
            BusinessException,
        )

        if start_date and end_date and start_date > end_date:
            raise BusinessException("开始日期不能晚于结束日期", status_code=400)
        zone = ZoneInfo("Asia/Shanghai")
        from applications.hidata_backend.hidata_common_backend.src.mapper.system_mapper import SystemMapper
        config = None if hispeed.uses_hispeed_catalog() else SystemMapper.get_active_config_by_key(CONFIG_KEY)
        tasks = GenerateTask.objects.exclude(task_type="workflow_snapshot")
        providers = AiProvider.objects.exclude(status=3)
        if hispeed.uses_hispeed_catalog():
            providers = providers.filter(code=hispeed.PROVIDER_CODE)
            tasks = tasks.filter(model__provider__code=hispeed.PROVIDER_CODE)
        if start_date:
            tasks = tasks.filter(
                created_at__gte=datetime.combine(start_date, time.min, zone)
            )
        if end_date:
            tasks = tasks.filter(
                created_at__lt=datetime.combine(
                    end_date + timedelta(days=1), time.min, zone
                )
            )
        # This application stores receipts in result_summary and pricing_snapshot. Only
        # select extra receipt fields when the installed ORM exposes them.
        fields = {field.name for field in GenerateTask._meta.fields}
        receipt_fields = []
        if "provider_result_snapshot" in fields:
            receipt_fields.extend(
                f"provider_result_snapshot__{key}"
                for key in ("provider_name", "model", "usage", "provider_request_id")
            )
        if "provider_succeeded_at" in fields:
            receipt_fields.append("provider_succeeded_at")
        data = summarize_provider_usage(
            tasks.values(
                "status",
                "cost_point",
                "pricing_snapshot",
                "created_at",
                "result_summary",
                *receipt_fields,
                "model__provider__code",
                "model__provider__name",
            ).iterator(chunk_size=1000),
            providers.values("code", "name"),
            accounting=config.config_value if config else {},
            start_date=start_date,
            end_date=end_date,
        )
        return {
            **data,
            "start_date": start_date.isoformat() if start_date else "",
            "end_date": end_date.isoformat() if end_date else "",
        }
