from __future__ import annotations

from typing import Any

from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    OperationLog,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity


class AdminAudit:
    """
    管理端操作审计写入层。

    复用已存在的 ``OperationLog`` 表（不新增任何数据库结构），
    在管理端各写接口执行成功后落一条审计记录。
    """

    @staticmethod
    @transaction.atomic
    def record(
        *,
        admin: User,
        action: str,
        resource_type: str = "",
        resource_id: str = "",
        description: str = "",
        request_method: str = "",
        request_path: str = "",
        ip_address: str = "",
        user_agent: str = "",
        status: str = "success",
        error_message: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> OperationLog:
        log = OperationLog(
            user=admin,
            username=admin.username or admin.account,
            action=action,
            resource_type=resource_type or None,
            resource_id=resource_id or None,
            description=description or None,
            request_method=request_method or None,
            request_path=request_path or None,
            ip_address=ip_address or None,
            user_agent=user_agent or None,
            status=status,
            error_message=error_message or None,
            metadata=metadata or {},
        )
        log.save()
        return log


def record_admin_audit(admin: AdminIdentity, **kwargs: Any) -> None:
    # Fail closed: an audited write must not silently succeed without an actor.
    admin_user = User.objects.get(id=admin.user_id)
    AdminAudit.record(admin=admin_user, **kwargs)
