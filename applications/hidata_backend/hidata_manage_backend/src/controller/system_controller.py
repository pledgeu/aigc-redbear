from fastapi import APIRouter, Query, Request

from applications.hidata_backend.hidata_common_backend.src.service.contact_service import WECHAT_GROUP_KEY

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    ConfigSaveSchema,
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.service import (
    record_admin_audit,
)
from applications.hidata_backend.hidata_manage_backend.src.service.manage_service import (
    ManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import (
    AdminIdentity,
    log_admin_operation,
)

router = APIRouter(prefix="/api/admin/system", tags=["admin-system"])


@router.get("/configs")
@django_db_connection
def admin_configs(
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(ManageService.list_configs(), "查询成功")


@router.put("/configs")
@django_db_connection
def admin_save_config(
    body: ConfigSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    cfg = ManageService.save_config(body.key, body.value)
    record_admin_audit(
        admin,
        action="config.update",
        resource_type="config",
        resource_id=body.key,
        description=f"修改系统配置 {body.key}",
        request_method="PUT",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="config.update",
        resource_type="config",
        resource_id=body.key,
        details={"key": body.key} if body.key == WECHAT_GROUP_KEY else {"key": body.key, "value": body.value},
    )
    return success_response(cfg, "保存成功")


@router.get("/operations")
@django_db_connection
def admin_operations(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_operations(offset=offset, limit=limit, keyword=keyword),
        "查询成功",
    )
