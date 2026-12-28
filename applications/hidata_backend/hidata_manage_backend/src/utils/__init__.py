from __future__ import annotations

from typing import Any

__all__ = ["AdminIdentity", "log_admin_operation", "require_admin"]


def __getattr__(name: str) -> Any:
    if name == "log_admin_operation":
        from applications.hidata_backend.hidata_manage_backend.src.utils.admin_event_logger import (
            log_admin_operation,
        )

        return log_admin_operation
    if name in {"AdminIdentity", "require_admin"}:
        from applications.hidata_backend.hidata_manage_backend.src.utils.security import (
            AdminIdentity,
            require_admin,
        )

        return {"AdminIdentity": AdminIdentity, "require_admin": require_admin}[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
