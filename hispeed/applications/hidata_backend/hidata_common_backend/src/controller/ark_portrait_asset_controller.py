from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile, status

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.ark_portrait_asset_schema import (
    ArkPortraitAssetPageResponse,
    ArkPortraitAssetResponse,
    ArkPortraitAssetUploadResponse,
    PortraitAssetProviderCode,
)
from applications.hidata_backend.hidata_common_backend.src.service.ark_portrait_asset_service import (
    ark_portrait_asset_service,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

ark_portrait_asset_router = APIRouter(
    prefix="/api/ark-portrait-assets",
    tags=["hidata_common_backend模块"],
)


@ark_portrait_asset_router.post(
    "/upload",
    response_model=ArkPortraitAssetUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="上传图片到虚拟人像资产组",
)
@django_db_connection
def upload_ark_portrait_asset(
    file: Annotated[UploadFile, File(description="需要上传的人像图片")],
    display_name: Annotated[
        str | None,
        Form(min_length=1, max_length=100, description="可选的用户展示名称"),
    ] = None,
    provider_code: Annotated[
        PortraitAssetProviderCode,
        Form(
            description=(
                "素材提供方：volcengine火山直连，oasis为OasisAPI，"
                "ecloud为移动云MoMA OpenAPI直连"
            )
        ),
    ] = "volcengine",
    user_id: int = Depends(get_current_user_id),
):
    return ark_portrait_asset_service.upload(
        user_id=user_id,
        upload_file=file,
        display_name=display_name,
        provider_code=provider_code,
    )


@ark_portrait_asset_router.get(
    "",
    response_model=ArkPortraitAssetPageResponse,
    summary="查询当前用户的人像素材列表",
)
@django_db_connection
def list_ark_portrait_assets(
    provider_code: PortraitAssetProviderCode = Query(
        ...,
        description=(
            "只查询指定平台的素材：volcengine火山直连，"
            "oasis为OasisAPI，ecloud为移动云MoMA OpenAPI直连"
        ),
    ),
    asset_status: str | None = Query(
        default=None,
        alias="status",
        max_length=20,
        description="可选的本地素材状态",
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    return ark_portrait_asset_service.list_user_assets(
        user_id=user_id,
        provider_code=provider_code,
        status=asset_status,
        offset=offset,
        limit=limit,
    )


@ark_portrait_asset_router.get(
    "/{record_id}",
    response_model=ArkPortraitAssetResponse,
    summary="查询并按需同步当前用户的人像素材",
)
@django_db_connection
def get_ark_portrait_asset(
    record_id: int = Path(..., ge=1),
    provider_code: PortraitAssetProviderCode = Query(
        ...,
        description="素材所属平台；必须与记录实际平台一致",
    ),
    refresh: bool = Query(default=True, description="是否同步远端素材状态"),
    user_id: int = Depends(get_current_user_id),
):
    return ark_portrait_asset_service.get_user_asset(
        user_id=user_id,
        record_id=record_id,
        provider_code=provider_code,
        refresh=refresh,
    )


@ark_portrait_asset_router.delete("/{asset_id}")
@django_db_connection
def hide_portrait_asset(asset_id: int = Path(ge=1), user_id: int = Depends(get_current_user_id)):
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.model.ark_assets_model import ArkPortraitAsset
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import success_response
    changed = ArkPortraitAsset.objects.filter(pk=asset_id, owner_user_id=user_id, deleted_at__isnull=True).update(deleted_at=timezone.now())
    if not changed:
        raise BusinessException("人像素材不存在", 404)
    return success_response(data={"id": asset_id, "deleted": True})
