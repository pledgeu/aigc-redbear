"""Read-only health from canonical task and payment records, never legacy streams."""

from datetime import timedelta
from math import ceil

from django.db.models import Count, Min
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Payment,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_manage_backend.src.service.worker_telemetry_service import (
    worker_telemetry,
)

VIDEO_TASK_TYPES = ("text_to_video", "image_to_video", "video_to_video")


def lane_tasks(queryset, lane):
    return (
        queryset.filter(task_type__in=VIDEO_TASK_TYPES)
        if lane == "video"
        else queryset.exclude(task_type__in=VIDEO_TASK_TYPES)
    )


def wait_percentiles(values):
    values = sorted(max(0, float(value)) for value in values)
    return {
        "sample_count": len(values),
        "p50_seconds": round(values[ceil(len(values) * 0.5) - 1], 2)
        if values
        else None,
        "p95_seconds": round(values[ceil(len(values) * 0.95) - 1], 2)
        if values
        else None,
        "max_seconds": round(values[-1], 2) if values else None,
    }


def operational_health():
    now = timezone.now()
    pending = GenerateTask.objects.filter(status="pending")
    age = lambda value: max(0, int((now - value).total_seconds())) if value else None
    by_lane = {}
    waits = {}
    for lane in ("interactive", "video"):
        tasks = lane_tasks(pending, lane)
        summary = tasks.aggregate(count=Count("id"), oldest=Min("submitted_at"))
        by_lane[lane] = {
            "count": summary["count"],
            "oldest_age_seconds": age(summary["oldest"]),
        }
        samples = GenerateTask.objects.filter(
            started_at__gte=now - timedelta(hours=24), started_at__isnull=False
        )
        samples = lane_tasks(samples, lane)
        waits[lane] = wait_percentiles(
            (start - submit).total_seconds()
            for start, submit in samples.order_by("-started_at").values_list(
                "started_at", "submitted_at"
            )[:5000]
        )
    processing = GenerateTask.objects.filter(status="processing")
    stale = processing.filter(started_at__lt=now - timedelta(hours=2)).count()
    ready = GenerateTask.objects.filter(status="pending", dispatch_status="pending")
    from applications.hidata_backend.hidata_common_backend.src.service.payment_credit import (
        with_payment_credit,
    )

    uncredited = with_payment_credit(
        Payment.objects.filter(status="success", order__status="paid")
    ).filter(has_payment_credit=False)

    reasons = []
    if stale:
        reasons.append("generation_stale_processing")
    uncredited_count = uncredited.count()
    if uncredited_count:
        reasons.append("payment_credit_missing")
    oldest = pending.aggregate(value=Min("submitted_at"))["value"]
    if oldest and age(oldest) > 300:
        reasons.append("generation_pending_over_5_minutes")
    telemetry = worker_telemetry()
    if not telemetry["available"]:
        reasons.append("worker_telemetry_unavailable")
    else:
        if not telemetry["workers_by_lane"]["interactive"]:
            reasons.append("generation_consumer_missing")
        if not telemetry["recovery_workers"]:
            reasons.append("maintenance_consumer_missing")
    return {
        "status": "degraded" if reasons else "ok",
        "reasons": reasons,
        "generation": {
            "pending_count": pending.count(),
            "oldest_pending_age_seconds": age(oldest),
            "processing_count": processing.count(),
            "stale_processing_count": stale,
            "outbox_ready_count": ready.count(),
            "oldest_outbox_age_seconds": age(
                ready.aggregate(value=Min("submitted_at"))["value"]
            ),
            "dead_letter_count": None,
            "workers": telemetry["workers"],
            "workers_by_lane": telemetry["workers_by_lane"],
            "pending_by_lane": by_lane,
            "queue_wait_24h": waits,
            "stream_depths": {},
            "telemetry_backend": "celery",
            "worker_telemetry_available": telemetry["available"],
            "worker_telemetry": {
                key: telemetry[key]
                for key in ("observed_at", "scope", "error", "sample_age_seconds")
            },
            "queue_sample_limit": 5000,
        },
        "payments": {
            "successful_without_credit_count": uncredited_count,
            "oldest_uncredited_age_seconds": age(
                uncredited.aggregate(value=Min("paid_at"))["value"]
            ),
            "recovery_workers": telemetry["recovery_workers"],
        },
    }
