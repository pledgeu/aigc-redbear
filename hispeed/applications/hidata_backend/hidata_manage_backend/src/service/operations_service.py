from __future__ import annotations

from typing import Any

from django.db.models import Q

from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    OperationLog,
)
from applications.hidata_backend.hidata_manage_backend.src.service.common_service import (
    AdminCommonService,
)


class OperationsManageService:
    @staticmethod
    def serialize_operation(op: OperationLog) -> dict[str, Any]:
        account = ""
        if getattr(op, "user_id", None) is not None and op.user is not None:
            account = op.user.account
        if not account:
            account = op.username or ""
        return {
            "id": op.id,
            "account": account,
            "action": op.action,
            "detail": op.description or "",
            "created_at": AdminCommonService.format_time(op.created_at),
        }

    @staticmethod
    def list_operations(
        offset: int = 0,
        limit: int = 20,
        keyword: str = "",
    ) -> dict[str, Any]:
        qs = OperationLog.objects.select_related("user").order_by("-created_at")
        kw = (keyword or "").strip()
        if kw:
            qs = qs.filter(
                Q(action__icontains=kw)
                | Q(description__icontains=kw)
                | Q(user__account__icontains=kw)
            )
        total = qs.count()
        return {
            "items": [
                OperationsManageService.serialize_operation(o)
                for o in qs[offset : offset + limit]
            ],
            "total": total,
        }

    # ================= AI 服务商 =================
