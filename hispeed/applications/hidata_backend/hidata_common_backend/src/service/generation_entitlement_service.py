from datetime import timedelta
from typing import Any

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    UserSubscription,
)
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (
    GenerationQuotaResponseSchema,
)


OPEN_ACCESS_PLAN_CODE = "open_access"
OPEN_ACCESS_LIMIT = 2_147_483_647


def build_generation_quota_response(
        user_id: int,
        subscription: UserSubscription | None = None,
) -> GenerationQuotaResponseSchema:
    """Report generation usage without requiring a purchased subscription.

    ``subscription`` remains accepted for backwards-compatible callers and
    historical snapshots, but it never controls whether a user may submit.
    Point balance validation is handled separately during task creation.
    """
    current_time = timezone.now()
    period_start = current_time.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    period_end = period_start + timedelta(days=1)
    active_task_count = GenerationMapper.count_user_active_tasks(user_id)
    submitted_task_count = GenerationMapper.count_user_submitted_tasks(
        user_id=user_id, period_start=period_start, period_end=period_end,
    )
    remaining_concurrent_tasks = max(
        OPEN_ACCESS_LIMIT - active_task_count,
        0,
    )

    return GenerationQuotaResponseSchema(
        subscription_id=(
            subscription.id
            if subscription is not None
            else 0
        ),
        plan_id=(
            getattr(
                subscription,
                "plan_id",
                getattr(
                    getattr(subscription, "plan", None),
                    "id",
                    0,
                ),
            )
            if subscription is not None
            else 0
        ),
        plan_code=OPEN_ACCESS_PLAN_CODE,
        generation_enabled=True,
        can_submit=True,
        blocked_reason=None,
        max_concurrent_tasks=OPEN_ACCESS_LIMIT,
        active_tasks=active_task_count,
        remaining_concurrent_tasks=remaining_concurrent_tasks,
        max_tasks_per_day=None,
        submitted_tasks_today=submitted_task_count,
        remaining_tasks_today=None,
        daily_period_start=period_start,
        daily_period_end=period_end,
    )


def validate_generation_entitlement(
        user_id: int,
) -> dict[str, Any]:
    """Return open access without package or quota database lookups."""
    del user_id
    current_time = timezone.now()
    period_start = current_time.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    period_end = period_start + timedelta(days=1)

    return {
        "access_mode": "open",
        "subscription_id": 0,
        "plan_id": 0,
        "plan_code": OPEN_ACCESS_PLAN_CODE,
        "generation_enabled": True,
        "max_concurrent_tasks": None,
        "max_tasks_per_day": None,
        "active_tasks_before_create": None,
        "submitted_tasks_before_create": None,
        "daily_period_start": period_start.isoformat(),
        "daily_period_end": period_end.isoformat(),
    }


def get_generation_quota(
        user_id: int,
) -> GenerationQuotaResponseSchema:
    """Read open-access generation usage without package dependencies."""
    return build_generation_quota_response(
        user_id=user_id,
        subscription=None,
    )
