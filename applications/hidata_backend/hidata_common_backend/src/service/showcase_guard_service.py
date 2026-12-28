from __future__ import annotations

import logging
from typing import Any, ClassVar

from django.db.models import F

from applications.hidata_backend.hidata_common_backend.src.model.showcase_model import (
    ShowcaseProject,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)

logger = logging.getLogger(__name__)


class ShowcaseGuardService:
    """Redis-backed abuse controls for expensive gallery operations."""

    LIMITS: ClassVar[dict[str, tuple[int, int]]] = {
        "publish": (10, 3600),
        "finalize": (20, 3600),
        "remix": (30, 3600),
    }
    VIEW_DEDUP_TTL_SECONDS = 6 * 3600

    @staticmethod
    def enforce(user_id: int, operation: str) -> None:
        try:
            limit, ttl = ShowcaseGuardService.LIMITS[operation]
        except KeyError as exc:
            raise ValueError("unsupported showcase rate-limit operation") from exc
        try:
            count = redis_util.increment(
                f"showcase:rate:{operation}:user:{user_id}",
                ttl_seconds=ttl,
            )
        except RedisUtilError as exc:
            logger.error("Showcase mutation rate limiter unavailable: %s", exc)
            raise BusinessException(
                "作品广场安全服务暂时不可用，请稍后重试",
                503,
            ) from exc
        if count > limit:
            raise BusinessException("操作过于频繁，请稍后重试", 429)

    @staticmethod
    def record_unique_view(
        user_id: int,
        project_id: int,
        public_id: Any,
    ) -> bool:
        """Count at most one view per user/project in a six-hour window."""
        try:
            first_view = redis_util.set_if_absent(
                f"showcase:view:{public_id}:user:{user_id}",
                1,
                ShowcaseGuardService.VIEW_DEDUP_TTL_SECONDS,
            )
        except RedisUtilError as exc:
            # Reading a published snapshot remains available if analytics is
            # temporarily unavailable. We deliberately skip the DB increment.
            logger.warning("Showcase view de-duplication unavailable: %s", exc)
            return False
        if first_view:
            ShowcaseProject.objects.filter(id=project_id).update(
                view_count=F("view_count") + 1
            )
        return first_view
