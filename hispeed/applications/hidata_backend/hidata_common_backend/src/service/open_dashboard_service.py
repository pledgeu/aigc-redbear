"""Application-scoped HiSpeed reporting, independent of supplier execution.

The caller supplies the already-authorized generation queryset. Costs come from
settled task points, never from frozen/adjustment ledger rows or quoted prices.
The legacy rolling-window totals retain their meaning; only grouping uses the
selected reporting timezone. Archived console records remain part of accounting.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import Case, CharField, Count, F, Q, Sum, Value, When
from django.db.models.functions import TruncDate
from django.utils import timezone

from .billing_read_snapshot import consistent_billing_read


@consistent_billing_read
def usage_report(owned_rows, *, days=30, report_timezone="Asia/Shanghai"):
    end = timezone.now()
    start = end - timedelta(days=days)
    zone = ZoneInfo(report_timezone)
    from .seedance_public import MODEL
    from applications.hidata_backend.shared.providers.dreamkey import CODE
    query = owned_rows.filter(created_at__gte=start, created_at__lte=end).annotate(
        _customer_model=Case(When(public_model=CODE, then=Value(MODEL)),
                            default=F("public_model"), output_field=CharField()))
    totals = query.aggregate(
        request_count=Count("id"), charged_points=Sum("task__cost_point"),
        model_count=Count("_customer_model", distinct=True),
        succeeded_count=Count("id", filter=Q(task__status="success")),
        failed_count=Count("id", filter=Q(task__status="failed")),
        active_count=Count("id", filter=Q(task__status__in=["pending", "processing"])),
    )
    totals["charged_points"] = totals["charged_points"] or 0
    models = [{"model": row["_customer_model"], "request_count": row["request_count"],
               "charged_points": row["charged_points"] or 0}
        for row in query.values("_customer_model").annotate(request_count=Count("id"),
            charged_points=Sum("task__cost_point")).order_by("-request_count", "_customer_model")]
    chart_models = [row["model"] for row in models[:8]]
    by_day = query.annotate(day=TruncDate("created_at", tzinfo=zone), chart_model=Case(
        When(_customer_model__in=chart_models, then=F("_customer_model")),
        default=Value("__other__"), output_field=CharField(),
    )).values("day", "chart_model").annotate(request_count=Count("id"), charged_points=Sum("task__cost_point"))
    # A rolling 30×24h window can touch 31 calendar dates. Empty dates are real
    # zeroes, and the two boundary dates contain only events within this window.
    daily = {}
    date, last = start.astimezone(zone).date(), end.astimezone(zone).date()
    while date <= last:
        daily[date] = {"date": date.isoformat(), "request_count": 0, "charged_points": 0, "models": []}
        date += timedelta(days=1)
    for row in by_day:
        bucket = daily[row["day"]]
        points = row["charged_points"] or 0
        bucket["request_count"] += row["request_count"]
        bucket["charged_points"] += points
        bucket["models"].append({"model": row["chart_model"], "request_count": row["request_count"], "charged_points": points})
    if any(row["model"] not in chart_models for row in models):
        chart_models.append("__other__")
    return {**totals, "period_days": days, "top_models": models[:10], "models": models,
            "chart_models": chart_models, "daily": list(daily.values()), "timezone": report_timezone,
            "start_at": start, "end_at": end}
