"""Bounded, cached Celery consumer inspection; never dispatches business tasks."""

from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from kombu.exceptions import OperationalError
from redis.exceptions import RedisError

CACHE_SECONDS = 15
_cache_lock = Lock()
_cached_at = None
_cached_report = None


def consumer_report(replies, generation_queue, maintenance_queue):
    """A reply proves current reachability, not historical heartbeat continuity."""
    workers = []
    generation = []
    maintenance = []
    observed_at = datetime.now(UTC).isoformat()
    for name, queues in sorted((replies or {}).items()):
        if not isinstance(name, str) or not isinstance(queues, list):
            continue
        names = sorted(
            {
                q["name"]
                for q in queues
                if isinstance(q, dict) and isinstance(q.get("name"), str)
            }
        )
        worker = {
            "service": "celery",
            "instance": name,
            "release": "未上报",
            "age_seconds": 0,
            "queues": names,
        }
        workers.append(worker)
        if generation_queue in names:
            generation.append(worker)
        if maintenance_queue in names:
            maintenance.append(worker)
    available = bool(workers)
    return {
        "available": available,
        "observed_at": observed_at,
        "scope": "celery_active_consumers",
        "error": None if available else "no_worker_replies",
        "workers": workers,
        # Both modalities use the target's shared generation queue.
        "workers_by_lane": {"interactive": generation, "video": generation},
        "recovery_workers": maintenance,
    }


def _inspect_consumers():
    from celery import Celery

    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )

    if not settings.CELERY_BROKER_URL:
        raise ValueError("broker_not_configured")
    app = Celery("hidata_manage_inspection", broker=settings.CELERY_BROKER_URL)
    app.conf.update(
        broker_connection_timeout=1,
        broker_connection_retry=False,
        broker_pool_limit=0,
        broker_transport_options={
            "socket_timeout": 1,
            "socket_connect_timeout": 1,
            "retry_on_timeout": False,
            "max_retries": 0,
        },
    )
    try:
        replies = app.control.inspect(timeout=0.75).active_queues()
        return consumer_report(
            replies,
            settings.CELERY_TASK_DEFAULT_QUEUE,
            settings.CELERY_MAINTENANCE_QUEUE,
        )
    finally:
        app.close()


def worker_telemetry():
    global _cached_at, _cached_report
    with _cache_lock:
        now = monotonic()
        if _cached_at is None or now - _cached_at >= CACHE_SECONDS:
            try:
                report = _inspect_consumers()
            except (OSError, ValueError, OperationalError, RedisError):
                # Broker exceptions may embed credentials; never expose their text.
                report = consumer_report({}, None, None)
                report["error"] = "inspection_unavailable"
            _cached_report, _cached_at = report, monotonic()
        elapsed = max(0, int(monotonic() - _cached_at))
        aged = lambda items: [{**w, "age_seconds": elapsed} for w in items]
        return {
            **_cached_report,
            "sample_age_seconds": elapsed,
            "workers": aged(_cached_report["workers"]),
            "workers_by_lane": {
                lane: aged(items)
                for lane, items in _cached_report["workers_by_lane"].items()
            },
            "recovery_workers": aged(_cached_report["recovery_workers"]),
        }
