from datetime import date
from typing import Literal
from django.db import transaction

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    UserInviteSchema,
    UserPasswordResetSchema,
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.service import (
    record_admin_audit,
)
from applications.hidata_backend.hidata_manage_backend.src.service.manage_service import (
    ManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.consumption_export_service import export_user_consumption
from applications.hidata_backend.hidata_manage_backend.src.utils import (
    AdminIdentity,
    log_admin_operation,
)

router = APIRouter(prefix="/api/admin/users", tags=["admin-users"])


@router.get("")
@django_db_connection
def admin_users(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_users(offset=offset, limit=limit, keyword=keyword),
        "查询成功",
    )


@router.get("/consumption/export")
@django_db_connection
def admin_export_consumption(
    start_date: date = Query(..., description="开始日期（北京时间，含当天）"),
    end_date: date = Query(..., description="结束日期（北京时间，含当天）"),
    user_id: int | None = Query(default=None, ge=1),
    mode: Literal["consumption", "usage"] = Query(default="consumption"),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    output = export_user_consumption(start_date=start_date, end_date=end_date, user_id=user_id, mode=mode)
    scope = "all-users" if user_id is None else f"user-{user_id}"
    filename = f"point-consumption_{scope}_{start_date}_{end_date}.xlsx"

    def chunks():
        try:
            while chunk := output.read(64 * 1024):
                yield chunk
        finally:
            output.close()

    return StreamingResponse(
        chunks(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
        background=BackgroundTask(output.close),
    )


@router.get("/consumption")
@django_db_connection
def admin_consumption(
    start_date: date = Query(..., description="开始日期（北京时间，含当天）"),
    end_date: date = Query(..., description="结束日期（北京时间，含当天）"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    mode: Literal["consumption", "usage"] = Query(default="consumption"),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.get_user_consumption(
            start_date=start_date, end_date=end_date, offset=offset, limit=limit, mode=mode,
        ),
        "查询成功",
    )


from pydantic import BaseModel, Field, StrictBool
from applications.hidata_backend.hidata_common_backend.src.service.internal_staff_service import list_internal_staff, set_internal_staff

class InternalStaffRequest(BaseModel):
    account: str = Field(min_length=1, max_length=128)
    enabled: StrictBool

@router.get("/internal-staff")
@django_db_connection
def admin_internal_staff(keyword: str = Query(default="", max_length=128), offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=200), _admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(list_internal_staff(keyword, offset, limit), "查询成功")

@router.put("/internal-staff")
@django_db_connection
def admin_set_internal_staff(body: InternalStaffRequest, request: Request, admin: AdminIdentity = ADMIN_REQUIRED):
    from django.db import transaction
    with transaction.atomic():
        result = set_internal_staff(body.account, body.enabled)
        record_admin_audit(admin, action="user.internal_staff.add" if body.enabled else "user.internal_staff.remove", resource_type="user", resource_id=str(result["id"]), description=f"内部员工存储权益：{body.account}", request_method="PUT", request_path=str(request.url.path), ip_address=request.client.host if request.client else "", user_agent=request.headers.get("user-agent") or "")
    return success_response(result, "已加入内部员工名单" if body.enabled else "已移出内部员工名单")


@router.get("/{user_id}")
@django_db_connection
def admin_user_detail(
    user_id: int,
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.get_user_detail(user_id),
        "查询成功",
    )


@router.get("/{user_id}/consumption")
@django_db_connection
def admin_user_consumption(
    user_id: int,
    start_date: date = Query(..., description="开始日期（北京时间，含当天）"),
    end_date: date = Query(..., description="结束日期（北京时间，含当天）"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    mode: Literal["consumption", "usage"] = Query(default="consumption"),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.get_user_consumption(
            user_id, start_date=start_date, end_date=end_date,
            offset=offset, limit=limit, mode=mode,
        ),
        "查询成功",
    )


@router.patch("/{user_id}/toggle")
@django_db_connection
@transaction.atomic
def admin_toggle_user(
    user_id: int,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    enabled = ManageService.toggle_user(user_id)
    action = "user.enable" if enabled else "user.disable"
    record_admin_audit(
        admin,
        action=action,
        resource_type="user",
        resource_id=str(user_id),
        request_method="PATCH",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action=action,
        resource_type="user",
        resource_id=str(user_id),
        details={"disabled": not enabled},
    )
    return success_response({"disabled": not enabled}, "操作成功")


@router.patch("/{user_id}/password")
@django_db_connection
@transaction.atomic
def admin_reset_user_password(
    user_id: int,
    body: UserPasswordResetSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    result = ManageService.reset_user_password(user_id, body.new_password)
    record_admin_audit(
        admin,
        action="user.password.reset",
        resource_type="user",
        resource_id=str(user_id),
        description=f"重置用户 {user_id} 密码",
        request_method="PATCH",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="user.password.reset",
        resource_type="user",
        resource_id=str(user_id),
        details={"password_reset": True},
    )
    return success_response(result, "密码已重置")


@router.post("/invite")
@django_db_connection
@transaction.atomic
def admin_invite_user(
    body: UserInviteSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    user = ManageService.invite_user(
        account=body.account,
        temporary_password=body.temporary_password,
        username=body.username,
        email=body.email,
        role=body.role,
        initial_points=body.initial_points,
        admin=admin,
    )
    record_admin_audit(
        admin,
        action="user.invite",
        resource_type="user",
        resource_id=str(user["id"]),
        metadata={"operator": {"id": admin.user_id, "account": admin.account},
                  "initial_points": body.initial_points},
        description=f"邀请账号 {user['account']}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="user.invite",
        resource_type="user",
        resource_id=str(user["id"]),
        details={
            "account": body.account,
            "email": body.email,
            "role": body.role,
            "initial_points": body.initial_points,
        },
    )
    return success_response(user, "账号已创建")


@router.post("/{user_id}/unlock-login")
@django_db_connection
@transaction.atomic
def admin_unlock_login(user_id: int, request: Request, admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.service.login_guard_service import unlock_user
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    user = User.objects.filter(id=user_id).first()
    if user is None:
        raise BusinessException("用户不存在", status_code=404)
    unlock_user(user)
    record_admin_audit(
        admin, action="user.login.unlock", resource_type="user", resource_id=str(user_id),
        description="解除登录冷却和封锁（账号密码及后台访问认证）",
        request_method="POST", request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    return success_response({"id": user_id}, "登录限制已解除")
