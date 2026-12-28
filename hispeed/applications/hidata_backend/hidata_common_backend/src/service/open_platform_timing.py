"""Small, bounded stage metadata for open-platform tasks, including retries.

Times describe events observed by the application. In particular result_observed_at is not
the supplier's completion time. First observations survive retries and idempotent
replays, so durations that span recovery also include the time spent recovering.
"""
from contextvars import ContextVar
from datetime import datetime, timezone


TIMING_KEY = "_open_timing"
REQUEST_STARTED_AT: ContextVar[datetime | None] = ContextVar("open_platform_request_started_at", default=None)
STAGES = frozenset({
    "request_received_at", "submission_prepared_at", "task_committed_at",
    "dispatch_started_at", "worker_started_at", "upstream_submit_started_at",
    "upstream_accepted_at", "upstream_poll_started_at", "result_observed_at",
    "output_persistence_started_at", "output_persisted_at", "settlement_finished_at",
    "refund_finished_at",
})
DURATIONS = {
    "submission_prepare_ms": ("request_received_at", "submission_prepared_at"),
    "acceptance_ms": ("request_received_at", "task_committed_at"),
    "dispatch_to_worker_ms": ("dispatch_started_at", "worker_started_at"),
    "worker_to_submit_ms": ("worker_started_at", "upstream_submit_started_at"),
    "upstream_acceptance_ms": ("upstream_submit_started_at", "upstream_accepted_at"),
    "accepted_to_result_observed_ms": ("upstream_accepted_at", "result_observed_at"),
    "output_persistence_ms": ("output_persistence_started_at", "output_persisted_at"),
    "settlement_ms": ("output_persisted_at", "settlement_finished_at"),
    "request_to_settlement_ms": ("request_received_at", "settlement_finished_at"),
}


def record_stage(summary, stage, *, at=None, create=False):
    """Return fresh JSON metadata, preserving only bounded numeric observations."""
    if stage not in STAGES:
        raise ValueError("Unknown open-platform timing stage")
    summary = dict(summary or {})
    previous = summary.get(TIMING_KEY)
    if not isinstance(previous, dict) and not create:
        return summary
    previous_events = previous.get("events", {}) if isinstance(previous, dict) else {}
    if not isinstance(previous_events, dict):
        previous_events = {}
    events = {name: value for name, value in previous_events.items()
              if name in STAGES and type(value) is int and value >= 0}
    observed = at or datetime.now(timezone.utc)
    events.setdefault(stage, int(observed.timestamp() * 1000))
    durations = {name: events[end] - events[start] for name, (start, end) in DURATIONS.items()
                 if start in events and end in events and events[end] >= events[start]}
    summary[TIMING_KEY] = {"version": 1, "events": events, "durations_ms": durations}
    return summary


def record_task_stage(task, stage):
    """Enable old published tasks when first observed, leaving other jobs untouched."""
    summary = getattr(task, "result_summary", None) or {}
    route = (summary.get("_provider_job") or {}).get("route") or {}
    is_open = bool(route.get("open_published_route") or route.get("open_image_connection_id")
                   or route.get("open_media_connection_id"))
    task.result_summary = record_stage(summary, stage, create=is_open)
