"""Refresh a live Celery claim during blocking provider and checkpoint I/O."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from threading import Event, Thread
from time import monotonic

from django.db import connections
from django.utils import timezone
from loguru import logger

from ..model.generation_model import GenerateTask
from ..utils.inference_metrics import emit


def renew_claim(task_id: int, started_at: datetime) -> bool:
    # Never rotate the claim token or move a new owner's recovery deadline.
    return GenerateTask.objects.filter(
        pk=task_id, status="processing", started_at=started_at,
    ).update(updated_at=timezone.now()) == 1


@contextmanager
def execution_heartbeat(
    task_id: int, started_at: datetime, *, time_limit: int, interval: float = 30,
) -> Iterator[None]:
    """A stalled call must eventually become reclaimable, including solo workers."""
    started = monotonic()
    deadline = started + time_limit
    done = Event()

    def pulse():
        while not done.wait(interval) and monotonic() < deadline:
            try:
                if not renew_claim(task_id, started_at):
                    break
            except Exception as exc:
                # All durable state transitions independently verify ownership.
                logger.warning("Generation heartbeat unavailable: task_pk={}, type={}", task_id, type(exc).__name__)
            finally:
                # This connection belongs to the thread, not the worker.
                connections.close_all()

    thread = Thread(target=pulse, name="generation-heartbeat", daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=1)
        emit("worker", "delivery", "occupied", active_ms=(monotonic() - started) * 1000)
