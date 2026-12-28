"""Serialize and bound paid submissions without counting queries or idempotent replay."""
import math
from datetime import timedelta

from django.db import DatabaseError
from django.db.models import Count, Min, Q
from pydantic import ValidationError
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
    if getattr(caller, "quota_unavailable", False):
        raise BusinessException("请求额度服务暂不可用", 503)
    try:
        _enforce_owner(caller)
    except (DatabaseError, ValidationError):
        raise BusinessException("账户额度服务暂不可用", 503) from None


def _enforce_owner(caller):
    if not User.objects.select_for_update(no_key=True).filter(pk=caller.user_id, status=1).exists():
        raise BusinessException("账号当前不可用", 403)

    from .open_platform_operations import entitlement
    limits = entitlement(caller.user_id)
    per_minute = limits["submissions_per_minute"]
    app_concurrency = limits["application_concurrency"]
    account_concurrency = limits["account_concurrency"]
    now = timezone.now()
    active = Q(task__status__in=ACTIVE_STATUSES)
    recent = Q(task__created_at__gt=now - timedelta(minutes=1))
    app = Q(application_id=caller.app_id)
    # Keep both window predicates on generate_tasks so PostgreSQL can combine
    # its status and created_at indexes. Scope the counters in the same snapshot.
    counts = OpenGeneration.objects.filter(
        active | recent, application__owner_id=caller.user_id, task__isnull=False,
    ).aggregate(
        submitted=Count("task_id", filter=app & recent),
        oldest=Min("task__created_at", filter=app & recent),
        application_count=Count("task_id", filter=app & active),
        owner_count=Count("task_id", filter=active),
    )
    if counts["submitted"] >= per_minute:
        remaining = 60 - (now - counts["oldest"]).total_seconds()
        _exceeded("当前应用提交过于频繁，请稍后重试", math.ceil(remaining))

    if counts["application_count"] >= app_concurrency:
        _exceeded("当前应用的在途任务已达到上限", 5)
    if counts["owner_count"] >= account_concurrency:
        _exceeded("当前账户的开放平台在途任务已达到上限", 5)
