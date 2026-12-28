"""Select a bounded, fair batch of queued and abandoned generation tasks."""
from collections.abc import Callable
from datetime import datetime, timedelta
from itertools import zip_longest

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import RedisUtilError, redis_util


def _stale_first(now: datetime) -> bool:
    # A single-slot batch cannot represent both queues. Rotate across Beat
    # workers, falling back to the configured scan clock if Redis is down.
    try:
        turn = redis_util.increment("generation:recovery:turn", ttl_seconds=86400)
    except RedisUtilError:
        interval = max(1, int(settings.CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS or 60))
        turn = int(now.timestamp()) // interval
    return turn % 2 == 0


def _recovery_batch(pending: list[int], stale: list[int], limit: int, now: datetime) -> list[int]:
    if limit == 1 and pending and stale and _stale_first(now):
        pending, stale = stale, pending
    # Preserve the age order of each query. A row may change state between
    # reads, so deduplicate before applying the shared batch limit.
    selected: dict[int, None] = {}
    for pair in zip_longest(pending, stale):
        for task_id in pair:
            if task_id is not None:
                selected[task_id] = None
                if len(selected) == limit:
                    return list(selected)
    return list(selected)


def recover_dispatch_tasks(*, stale_before: datetime, dispatch: Callable[..., str | None]) -> dict[str, int]:
    try:
        grace = int(settings.CELERY_DISPATCH_RECOVERY_GRACE_SECONDS)
        limit = int(settings.CELERY_DISPATCH_RECOVERY_BATCH_SIZE)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Celery投递恢复配置格式不正确") from exc
    if not 1 <= grace <= 3600:
        raise RuntimeError("Celery投递恢复宽限时间必须在1到3600秒之间")
    if not 1 <= limit <= 1000:
        raise RuntimeError("Celery投递恢复批量必须在1到1000之间")

    now = timezone.now()
    retry_before = now - timedelta(seconds=grace)
    pending = GenerationMapper.list_dispatch_recovery_task_ids(retry_before=retry_before, limit=limit)
    stale = GenerationMapper.list_provider_recovery_task_ids(stale_before, limit, retry_before=retry_before)
    batch = _recovery_batch(pending, stale, limit, now)
    counts = {"candidate_count": len(batch), "published_count": 0, "skipped_count": 0, "failed_count": 0}
    for task_id in batch:
        try:
            published = dispatch(task_id, retry_before=retry_before, stale_before=stale_before)
        except BusinessException:
            # The broker is shared. Stop on the first failed publication.
            counts["failed_count"] += 1
            break
        counts["published_count" if published is not None else "skipped_count"] += 1
    return counts
