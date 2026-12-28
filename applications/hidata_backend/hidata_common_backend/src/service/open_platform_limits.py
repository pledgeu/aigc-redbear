"""Serialize and bound paid submissions without counting queries or idempotent replay."""
import math
from datetime import timedelta

from django.db.models import Count, Min, Q
from django.utils import timezone

from ..config.settings import settings
from ..model.open_platform_model import OpenGeneration
from ..model.users_model import User
from ..utils.exception import BusinessException


DEFAULT_LIMITS = {
    "OPEN_PLATFORM_SUBMISSIONS_PER_MINUTE": 60,
    "OPEN_PLATFORM_APPLICATION_CONCURRENCY": 2,
    "OPEN_PLATFORM_ACCOUNT_CONCURRENCY": 10,
}
ACTIVE_STATUSES = ("pending", "processing")


def _limit(name):
    value = getattr(settings, name, None)
    if value is None:
        return DEFAULT_LIMITS[name]
    if type(value) is not int or value < 1:
        raise BusinessException("开放平台额度配置无效", 503)
    return value


def _exceeded(message, retry_after):
    error = BusinessException(message, 429)
    error.retry_after = max(1, int(retry_after))
    raise error


def enforce_submission_limits(caller):
    """Called inside the transaction after restoring any accepted idempotent task.

    PostgreSQL locks the account until commit, so concurrent requests from different
    applications cannot both pass the account-wide count before their tasks exist.
    Failed submissions roll back their reservation and consume no quota.
    """
    owner = User.objects.select_for_update().filter(pk=caller.user_id, status=1).first()
    if owner is None:
        raise BusinessException("账号当前不可用", 403)

    from .open_platform_operations import entitlement
    limits = entitlement(caller.user_id)
    per_minute = limits["submissions_per_minute"]
    app_concurrency = limits["application_concurrency"]
    account_concurrency = limits["account_concurrency"]
    now = timezone.now()
    accepted = OpenGeneration.objects.filter(application__owner_id=caller.user_id, task__isnull=False)
    app_tasks = accepted.filter(application_id=caller.app_id)
    recent = app_tasks.filter(task__created_at__gt=now - timedelta(minutes=1)).aggregate(
        count=Count("id"), oldest=Min("task__created_at"),
    )
    if recent["count"] >= per_minute:
        remaining = 60 - (now - recent["oldest"]).total_seconds()
        _exceeded("当前应用提交过于频繁，请稍后重试", math.ceil(remaining))

    active = accepted.filter(task__status__in=ACTIVE_STATUSES).aggregate(
        owner_count=Count("id"), application_count=Count("id", filter=Q(application_id=caller.app_id)),
    )
    if active["application_count"] >= app_concurrency:
        _exceeded("当前应用的在途任务已达到上限", 5)
    if active["owner_count"] >= account_concurrency:
        _exceeded("当前账户的开放平台在途任务已达到上限", 5)
