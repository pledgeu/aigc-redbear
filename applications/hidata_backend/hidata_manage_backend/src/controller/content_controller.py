from fastapi import APIRouter, Request

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    ContentVisibilitySchema,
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

router = APIRouter(prefix="/api/admin/content", tags=["admin-content"])


@router.delete("/{task_id}")
@django_db_connection
def admin_delete_content(
    task_id: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    affected = ManageService.delete_assets_by_task(task_id)
    record_admin_audit(
        admin,
        action="content.delete",
        resource_type="content",
        resource_id=task_id,
        description=f"删除任务 {task_id} 的内容（{affected} 条作品）",
        request_method="DELETE",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="content.delete",
        resource_type="content",
        resource_id=task_id,
        details={"affected": affected},
    )
    return success_response({"affected": affected}, "删除成功")


@router.patch("/{task_id}/visibility")
@django_db_connection
def admin_toggle_content(
    task_id: str,
    body: ContentVisibilitySchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    affected = ManageService.set_assets_visibility(task_id, body.enabled)
    action = "content.enable" if body.enabled else "content.disable"
    action_label = "上架" if body.enabled else "隐藏"
    record_admin_audit(
        admin,
        action=action,
        resource_type="content",
        resource_id=task_id,
        description=f"任务 {task_id} 的内容{action_label}（{affected} 条）",
        request_method="PATCH",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action=action,
        resource_type="content",
        resource_id=task_id,
        details={"enabled": body.enabled, "affected": affected},
    )
    return success_response({"affected": affected}, "操作成功")
