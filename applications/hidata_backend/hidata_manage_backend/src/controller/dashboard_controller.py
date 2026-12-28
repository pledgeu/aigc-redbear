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
from applications.hidata_backend.hidata_manage_backend.src.service.manage_service import (
    ManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

router = APIRouter(prefix="/api/admin/dashboard", tags=["admin-dashboard"])


@router.get("/summary")
@django_db_connection
def admin_dashboard_summary(
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(ManageService.dashboard_summary(), "查询成功")
