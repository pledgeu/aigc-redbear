"""Operator-only operational reads. Do not mount on the public web application."""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, localcontext

from django.db import connection, transaction
from django.db.models import Count, F, Min, Q
from django.db.models.fields.json import KeyTransform
from django.utils import timezone

from ..model.open_platform_model import OpenGeneration
from ..model.open_webhook_model import OpenWebhookDelivery
from ..utils.inference_rollup import Histogram
from .open_platform_timing import DURATIONS, TIMING_KEY
from .open_task_contract import JOB_LOOKUP, PRODUCTION_TASK

TERMINAL = ("failed", "success", "cancelled")
MODALITIES = ("text", "image", "video", "audio")
RUNTIME_DURATIONS = ("queue_wait_ms", "provider_call_ms", "media_persist_ms")


def _active(now, slots):
    # Pending includes active upstream jobs and local recovery. Never present
    # this count as broker depth or as evidence of a provider outage.
    active = OpenGeneration.objects.filter(task__status__in=["pending", "processing"])
    review = (Q(task__error_code__in=("PROVIDER_RECONCILIATION_REQUIRED", "PROVIDER_SUBMISSION_UNKNOWN"))
              | Q(**{JOB_LOOKUP + "__reconciliation_manual_required": True})
              | Q(**{JOB_LOOKUP + "__phase": "unknown"}))
    checkpoint = Q(**{JOB_LOOKUP + "__phase": "completed"})
    pending = Q(task__status="pending")
    processing = Q(task__status="processing")
    if PRODUCTION_TASK:
        review |= Q(task__execution_stage="reconciliation_required")
        checkpoint |= Q(task__provider_succeeded_at__isnull=False)
        processing &= Q(task__lease_expires_at__gt=now)
    counts = active.aggregate(
        pending=Count("pk", filter=pending), processing=Count("pk", filter=Q(task__status="processing")),
        oldest_pending=Min("task__created_at", filter=pending),
        review=Count("pk", filter=review), paid_result_awaiting_delivery=Count("pk", filter=checkpoint),
        stale_holds=Count("pk", filter=Q(task__quoted_point__gt=0, task__updated_at__lt=now - timedelta(minutes=15))),
        claims=Count("pk", filter=processing),
    )
    oldest = counts.pop("oldest_pending")
    counts["oldest_pending_seconds"] = max(0, int((now - oldest).total_seconds())) if oldest else None
    counts["configured_slots"] = slots
    counts["claim_to_slot_ratio"] = round(counts["claims"] / slots, 5) if slots else None
    return counts


def _webhooks(now, start):
    # The denominator excludes cancelled, waiting and still-retrying events.
    hooks = OpenWebhookDelivery.objects.all()
    window = Q(created_at__gte=start, created_at__lt=now)
    counts = hooks.aggregate(
        delivered=Count("pk", filter=window & Q(status="delivered")),
        failed=Count("pk", filter=window & Q(status="failed")),
        retrying=Count("pk", filter=Q(status="retrying")),
        overdue=Count("pk", filter=Q(status__in=("pending", "retrying"), next_attempt_at__lte=now)),
        expired_leases=Count("pk", filter=Q(status__in=("queued", "delivering"), lease_until__lte=now)))
    total = counts["delivered"] + counts["failed"]
    counts["terminal_delivery_ratio"] = round(counts["delivered"] / total, 6) if total else None
    return counts


def _completed(now, start):
    # Select timing subdocuments, not large prompts, media URLs or provider receipts.
    timing_key = "platform_timings" if PRODUCTION_TASK else TIMING_KEY
    rows = (OpenGeneration.objects.filter(task__status__in=TERMINAL, task__finished_at__gte=start,
                                          task__finished_at__lt=now, task__user_id=F("application__owner_id"))
            .annotate(timing=KeyTransform(timing_key, "task__result_summary"))
            .values_list("task__task_type", "task__status", "task__created_at", "task__finished_at", "timing"))
    hist: dict[str, dict[str, Histogram]] = defaultdict(lambda: defaultdict(Histogram))
    counts: dict[str, Counter] = defaultdict(Counter)
    for task_type, status, accepted, finished, timing in rows.iterator(chunk_size=512):
        family = (task_type or "").split("_to_")[-1]
        if family not in MODALITIES:
            family = "other"
        counts[family][status] += 1
        times = hist[family]
        times["end_to_end_ms"].add((finished - accepted).total_seconds() * 1000)
        if not isinstance(timing, dict):
            continue
        if PRODUCTION_TASK:
            for key in RUNTIME_DURATIONS:
                if key in timing:
                    times[key].add(timing[key])
        else:
            durations = timing.get("durations_ms")
            if isinstance(durations, dict):
                for key in DURATIONS.keys() & durations.keys():
                    times[key].add(durations[key])
            events = timing.get("events")
            if isinstance(events, dict):
                queued, claimed = events.get("task_committed_at"), events.get("worker_started_at")
                if type(queued) is int and type(claimed) is int:
                    times["queue_wait_ms"].add(claimed - queued)
    return {key: {"outcomes": dict(counts[key]),
                  "durations": {field: stats.summary() for field, stats in sorted(times.items())}}
            for key, times in sorted(hist.items())}


def _database():
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT current_setting('max_connections')::int,
                   count(*) FILTER (WHERE backend_type='client backend'),
                   count(*) FILTER (WHERE datname=current_database() AND state='active'),
                   count(*) FILTER (WHERE datname=current_database() AND wait_event_type='Lock')
            FROM pg_stat_activity
        """)
        maximum, used, active, waiting = cursor.fetchone()
    return {"server_max_connections": maximum, "server_client_connections": used,
            "server_connection_ratio": round(used / maximum, 6) if maximum else None,
            "visible_active_in_database": active, "visible_waiting_for_locks": waiting}


def cache_pressure(client):
    """Optional server snapshot. No CLIENT LIST, addresses, task keys or command arguments."""
    data = client.info("clients")
    active, maximum = data.get("connected_clients"), data.get("maxclients")
    if type(active) is not int or active < 0 or type(maximum) is not int or maximum <= 0:
        raise ValueError("Incomplete Redis client counts")
    return {"server_clients": active, "server_max_clients": maximum,
            "server_connection_ratio": round(active / maximum, 6)}


def snapshot(*, minutes=60, worker_slots=None):
    if type(minutes) is not int or not 1 <= minutes <= 1440:
        raise ValueError("Window must be between 1 and 1440 minutes")
    if worker_slots is not None and (type(worker_slots) is not int or not 1 <= worker_slots <= 100000):
        raise ValueError("Invalid worker slot count")
    if connection.vendor != "postgresql" or connection.in_atomic_block or not connection.get_autocommit():
        raise RuntimeError("Requires an independent PostgreSQL connection")
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = '15s'")
            cursor.execute("SET LOCAL lock_timeout = '2s'")
        now = timezone.now()
        start = now - timedelta(minutes=minutes)
        return {"observed_at": now.isoformat(), "from": start.isoformat(),
                "active": _active(now, worker_slots), "webhooks": _webhooks(now, start),
                "completed": _completed(now, start), "database": _database()}


def contribution(report):
    """Value settled points at their locked price. Never label credits as cash receipts."""
    totals = report["totals"]
    with localcontext() as context:
        context.prec = 120
        charge = Decimal(str(totals.get("customer_charge_cny_day", "0")))
        cost = Decimal(str(totals.get("receipted_cost_cny_day", "0")))
        estimated = Decimal(str(totals.get("rule_cost_cny_day", "0")))
        clean = not report["issue_counts"]
        margin = charge - cost - estimated if clean else None
        return {
            "from": report["from"], "until_exclusive": report["until_exclusive"],
            "issue_counts": report["issue_counts"], "settled_point_value_cny": format(charge, "f"),
            "receipted_provider_cost_cny": format(cost, "f"), "rule_based_provider_cost_cny": format(estimated, "f"),
            "estimated_contribution_cny": format(margin, "f") if margin is not None else None,
            "estimated_margin_ratio": format(margin / charge, ".6f") if margin is not None and charge else None,
        }
