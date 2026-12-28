from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.service.media_delivery_service import thumbnail_response
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_manage_backend.src.config.runtime import (
    is_client_log_public_read_enabled,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    BackendTraceLogSchema,
    ClientLogSchema,
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.service.client_log_service import (
    ClientLogService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.log_service import (
    LogService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.trace_log_service import (
    TraceLogService,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

router = APIRouter(prefix="/api/admin/logs", tags=["admin-logs"])
CLIENT_LOG_READ_GUARD = None if is_client_log_public_read_enabled() else ADMIN_REQUIRED


@router.post("/backend", status_code=202)
def collect_backend_log(payload: BackendTraceLogSchema):
    return success_response(TraceLogService.append(payload), "backend log accepted")


@router.get("/trace/{request_id}")
def trace_timeline(
    request_id: str,
    _admin: AdminIdentity | None = CLIENT_LOG_READ_GUARD,
):
    return success_response(TraceLogService.timeline(request_id), "trace loaded")


@router.get("/health")
def log_health(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response({"status": "ok"}, "Admin log service is running")


@router.post("/client", status_code=202)
def collect_client_log(payload: ClientLogSchema):
    return success_response(
        ClientLogService.append(payload),
        "client log accepted",
    )


@router.get("/client")
def client_logs(
    service: str = Query(default="", max_length=80),
    level: str = Query(default="", pattern="^(|debug|info|warn|error)$"),
    keyword: str = Query(default="", max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AdminIdentity | None = CLIENT_LOG_READ_GUARD,
):
    return success_response(
        ClientLogService.list_logs(
            service=service,
            level=level,
            keyword=keyword,
            limit=limit,
            offset=offset,
        ),
        "查询成功",
    )


@router.get("/media/{file_id}")
@django_db_connection
def task_log_media(
    file_id: int,
    thumbnail: bool = Query(default=False),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    record = File.objects.filter(
        id=file_id,
        status=1,
    ).first()
    if record is None:
        raise HTTPException(
            status_code=404,
            detail="文件不存在",
        )
    try:
        if thumbnail:
            if record.storage_type != "oss":
                raise HTTPException(status_code=415, detail="该文件不支持缩略图")
            return thumbnail_response(record, "default")
        public_url = (FileService.build_access_url(record) if FileService.private_oss(record)
                      else str(record.public_url or "").strip())
    except BusinessException as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    if not public_url:
        raise HTTPException(
            status_code=404,
            detail="文件缺少 OSS 访问地址",
        )
    return RedirectResponse(url=public_url, status_code=307, headers={
        "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
    })


@router.get("/tasks")
@django_db_connection
def task_logs(
    status: str = Query(default="all", pattern="^(all|success|running|failed)$"),
    keyword: str = Query(default="", max_length=128),
    media_type: str = Query(default="", pattern="^(|image|video|audio|text)$"),
    user_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        LogService.list_task_logs(status, keyword, user_id, limit, offset, media_type),
        "查询成功",
    )


@router.get("/summary")
@django_db_connection
def task_log_summary(
    keyword: str = Query(default="", max_length=128),
    user_id: int | None = Query(default=None, ge=1),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        LogService.task_summary(keyword, user_id),
        "查询成功",
    )


@router.get("/users")
@django_db_connection
def task_log_users(
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(LogService.list_users(), "查询成功")


@router.get("/tasks/{task_id}")
@django_db_connection
def task_log_detail(
    task_id: str,
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    task = LogService.get_task_log(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return success_response(task, "查询成功")
