from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import can_access_admin

from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)


@dataclass(frozen=True)
class AdminIdentity:
    user_id: int
    account: str
    username: str
    role: str


@django_db_connection
def require_admin(
    user_id: int = Depends(
        get_current_user_id,
    ),
) -> AdminIdentity:
    user = User.objects.filter(id=user_id, status=1).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin identity",
        )
    if not can_access_admin(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Current account cannot access the admin backend",
        )
    return AdminIdentity(
        user.id,
        user.account,
        user.username or user.account,
        user.role,
    )
