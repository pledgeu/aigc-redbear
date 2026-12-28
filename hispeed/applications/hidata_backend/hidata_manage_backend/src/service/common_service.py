from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from django.utils import timezone


class AdminCommonService:
    SHANGHAI = ZoneInfo("Asia/Shanghai")

    @staticmethod
    def format_time(value: datetime | None) -> str:
        if value is None:
            return ""
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(AdminCommonService.SHANGHAI).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

    @staticmethod
    def page_clip(items: list[Any], offset: int, limit: int) -> list[Any]:
        return items[offset : offset + limit]

    # ================= 用户管理 =================
