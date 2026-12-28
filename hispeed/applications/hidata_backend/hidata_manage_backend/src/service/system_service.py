from __future__ import annotations

import json
from typing import Any

from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.service.contact_service import WECHAT_GROUP_KEY, validate_group_qr
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_operations import USER_LIMITS_PREFIX
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_manage_backend.src.service.common_service import (
    AdminCommonService,
)


class SystemManageService:
    @staticmethod
    def serialize_config(cfg: SystemConfig) -> dict[str, Any]:
        value = cfg.config_value
        if isinstance(value, (dict, list)):
            try:
                value = json.dumps(value, ensure_ascii=False)
            except (TypeError, ValueError):
                value = str(value)
        else:
            value = "" if value is None else str(value)
        return {
            "key": cfg.config_key,
            "value": value,
            "description": cfg.description or "",
            "updated_at": AdminCommonService.format_time(cfg.updated_at),
        }

    @staticmethod
    def list_configs() -> list[dict[str, Any]]:
        return [
            SystemManageService.serialize_config(c)
            for c in SystemConfig.objects.filter(status=1).exclude(
                config_key__startswith=USER_LIMITS_PREFIX,
            ).order_by("config_key")
        ]

    @staticmethod
    @transaction.atomic
    def save_config(key: str, value: str | None) -> dict[str, Any]:
        if key.startswith(USER_LIMITS_PREFIX):
            raise BusinessException("请在用户详情中调整并发额度", 422)
        if key == WECHAT_GROUP_KEY:
            validate_group_qr(value)
        cfg, _ = SystemConfig.objects.update_or_create(
            config_key=key,
            defaults={
                "config_value": value if value is not None else "",
                "status": 1,
            },
        )
        return SystemManageService.serialize_config(cfg)

    # ================= 套餐管理 =================
