from fastapi import (
    APIRouter,
    Depends,
    File as FastAPIFile,
    Path,
    Query,
    UploadFile,
    status,
)

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.files_schema import (
    FilePageResponseSchema,
    FileResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.files_service import (
    FileService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

files_router = APIRouter(prefix="/api/files", tags=["hidata_common_backend模块"])


@files_router.post(
    "/upload", response_model=FileResponseSchema, status_code=status.HTTP_201_CREATED
)
@django_db_connection
def upload_file(
    file: UploadFile = FastAPIFile(..., description="需要上传的文件"),
    user_id: int = Depends(get_current_user_id),
):
    """
    上传当前用户文件

    请求类型：
    multipart/form-data

    表单字段：
    file
    """
    return FileService.upload_file(user_id=user_id, upload_file=file)


@files_router.get("", response_model=FilePageResponseSchema)
@django_db_connection
def list_user_files(
    file_type: str | None = Query(
        default=None,
        max_length=50,
        description=("文件类型：image、video、audio、document、model"),
    ),
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
    limit: int = Query(default=20, ge=1, le=100, description="每页数量"),
    user_id: int = Depends(get_current_user_id),
):
    """
    分页查询当前用户的正常文件

    可通过file_type筛选文件类型。
    只返回status=1的文件。
    """
    return FileService.list_user_files(
        user_id=user_id, file_type=file_type, offset=offset, limit=limit
    )


@files_router.get("/storage")
@django_db_connection
def get_storage_usage(user_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.service.storage_quota_service import (
        storage_usage,
    )

    FileService._validate_active_user(user_id)
    return storage_usage(user_id)


@files_router.get("/{file_id}", response_model=FileResponseSchema)
@django_db_connection
def get_user_file(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user_id: int = Depends(get_current_user_id),
):
    """
    查询当前用户的文件详情

    文件必须属于当前登录用户，
    防止通过文件ID越权查询其他用户文件。
    """
    return FileService.get_user_file(user_id=user_id, file_id=file_id)


@files_router.delete("/{file_id}")
@django_db_connection
def delete_user_file(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user_id: int = Depends(get_current_user_id),
):
    """
    软删除当前用户文件

    只把files.status从1修改为2，
    暂时不删除OSS对象。
    """
    lifecycle = FileService.delete_user_file(user_id=user_id, file_id=file_id)

    return {"message": "文件已进入删除宽限期", **lifecycle}


@files_router.post("/{file_id}/restore", response_model=FileResponseSchema)
@django_db_connection
def restore_user_file(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user_id: int = Depends(get_current_user_id),
):
    """在物理删除前恢复当前用户的文件。"""
    return FileService.restore_user_file(user_id=user_id, file_id=file_id)
