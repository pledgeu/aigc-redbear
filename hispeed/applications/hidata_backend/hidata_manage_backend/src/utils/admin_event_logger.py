from __future__ import annotations

import logging
from typing import Any, Protocol

from fastapi import Request

from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    current_request_id,
    redact,
)

logger = logging.getLogger("hidata.manage.admin_event")


class AdminLogIdentity(Protocol):
    user_id: int
    account: str
    role: str


def log_admin_operation(
    *,
    admin: AdminLogIdentity,
    request: Request,
    action: str,
    resource_type: str,
    resource_id: str,
    result: str = "succeeded",
    details: dict[str, Any] | None = None,
) -> None:
    logger.info(
        f"admin_operation_{result}",
        extra={
            "request_id": current_request_id(),
            "admin_id": admin.user_id,
            "admin_account": admin.account,
            "admin_role": admin.role,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "request_method": request.method,
            "request_path": str(request.url.path),
            "client_ip": request.client.host if request.client else "",
            "user_agent": request.headers.get("user-agent") or "",
            "details": redact(details or {}),
        },
    )
