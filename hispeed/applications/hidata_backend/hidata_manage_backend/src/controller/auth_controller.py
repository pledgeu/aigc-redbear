from fastapi import APIRouter

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

router = APIRouter(prefix="/api/admin/auth", tags=["admin-auth"])


@router.get("/me")
@django_db_connection
def current_admin(admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(
        {
            "id": admin.user_id,
            "account": admin.account,
            "username": admin.username,
            "role": admin.role,
        },
        "管理员身份验证成功",
    )
