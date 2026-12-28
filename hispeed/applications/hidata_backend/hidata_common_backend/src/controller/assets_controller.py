from typing import Literal
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import ResponseApi, success_response
from applications.hidata_backend.hidata_common_backend.src.schema.assets_schema import AssetFolderRequest, AssetLibraryBatchRequest
from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
)

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.assets_schema import (
    AssetDetailResponseSchema,
    AssetPageResponseSchema,
    AssetUpdateSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.assets_service import (
    AssetService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

assets_router = APIRouter(prefix="/api/assets", tags=["hidata_common_backend模块"])


@assets_router.get("", response_model=AssetPageResponseSchema)
@django_db_connection
def list_user_assets(
    asset_type: str | None = Query(
        default=None,
        max_length=50,
        description=("作品类型：image、video、audio、text、document"),
    ),
    visibility: str | None = Query(
        default=None, max_length=20, description=("作品可见性：private、public")
    ),
    keyword: str | None = Query(
        default=None, max_length=200, description="作品标题或描述搜索关键词"
    ),
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
    limit: int = Query(default=20, ge=1, le=100, description="每页数量"),
    user_id: int = Depends(get_current_user_id),
):
    """
    分页查询当前用户作品。

    支持按照作品类型、可见性和关键词筛选；
    只返回status=1的正常作品。
    """
    return AssetService.list_user_assets(
        user_id=user_id,
        asset_type=asset_type,
        visibility=visibility,
        keyword=keyword,
        offset=offset,
        limit=limit,
    )


@assets_router.get("/library", response_model=ResponseApi[dict])
@django_db_connection
def list_library_files(
    kind: Literal["all", "image", "video", "audio"] = "all",
    page: int = Query(default=1, ge=1), page_size: int = Query(default=60, ge=1, le=100),
    keyword: str = Query(default="", max_length=200),
    source: Literal["all", "upload", "generated"] = "all",
    sort: Literal["newest", "oldest", "name"] = "newest",
    folder_id: str | None = Query(default=None, max_length=80),
    favorite: bool = False, archived: bool = False,
    user_id: int = Depends(get_current_user_id),
):
    return success_response(AssetService.list_library_files(
        user_id, kind=kind, page=page, page_size=page_size, keyword=keyword,
        source=source, sort=sort, folder_id=folder_id, favorite=favorite, archived=archived,
    ))


@assets_router.get("/folders", response_model=ResponseApi[dict])
@django_db_connection
def list_library_folders(user_id: int = Depends(get_current_user_id)):
    return success_response({"folders": AssetService.library_folders(user_id)})


@assets_router.post("/folders", response_model=ResponseApi[dict])
@django_db_connection
def create_library_folder(request: AssetFolderRequest, user_id: int = Depends(get_current_user_id)):
    return success_response(AssetService.create_library_folder(user_id, request.name))


@assets_router.patch("/batch", response_model=ResponseApi[dict])
@django_db_connection
def update_library_files(request: AssetLibraryBatchRequest, user_id: int = Depends(get_current_user_id)):
    return success_response(AssetService.update_library_files(user_id, request))


@assets_router.get("/{asset_id}", response_model=AssetDetailResponseSchema)
@django_db_connection
def get_user_asset_detail(
    asset_id: int = Path(..., ge=1, description="作品ID"),
    user_id: int = Depends(get_current_user_id),
):
    """
    查询当前用户作品详情。

    作品必须属于当前登录用户，
    防止通过作品ID越权查询。
    """
    return AssetService.get_user_asset_detail(user_id=user_id, asset_id=asset_id)


@assets_router.patch("/{asset_id}", response_model=AssetDetailResponseSchema)
@django_db_connection
def update_user_asset(
    request: AssetUpdateSchema,
    asset_id: int = Path(..., ge=1, description="作品ID"),
    user_id: int = Depends(get_current_user_id),
):
    """
    修改当前用户作品。

    支持修改标题、描述和可见性；
    未提供的字段保持不变。
    """
    return AssetService.update_user_asset(
        user_id=user_id, asset_id=asset_id, request=request
    )


@assets_router.delete("/{asset_id}")
@django_db_connection
def delete_user_asset(
    asset_id: int = Path(..., ge=1, description="作品ID"),
    user_id: int = Depends(get_current_user_id),
):
    """
    从当前用户作品库移除作品。

    只把user_assets.status从1修改为2；
    不删除生成任务、输出记录、文件或OSS对象。
    """
    AssetService.delete_user_asset(user_id=user_id, asset_id=asset_id)

    return {"message": "作品删除成功"}
