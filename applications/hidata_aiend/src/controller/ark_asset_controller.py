from fastapi import APIRouter, Path, Query

from applications.hidata_aiend.src.schema.ark_asset_schema import (
    ArkAssetCreateRequest,
    ArkAssetCreateResponse,
    ArkAssetDetailResponse,
    ArkAssetSearchRequest,
    ArkAssetSearchResponse,
    AssetProviderCode,
)
from applications.hidata_aiend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_aiend.src.service.ark_asset_service import ark_asset_service

ark_asset_router = APIRouter(
    prefix="/hidata_aiend_ark_assets",
    tags=["hidata_aiend模块"],
)


@ark_asset_router.post(
    "/create",
    response_model=ResponseApi[ArkAssetCreateResponse],
    summary="创建虚拟人像图片素材",
)
def create_ark_asset(request: ArkAssetCreateRequest):
    result = ark_asset_service.create(request)

    return success_response(data=result)


@ark_asset_router.post(
    "/search",
    response_model=ResponseApi[ArkAssetSearchResponse],
    summary="按稳定名称精确查询虚拟人像素材",
)
def search_ark_assets(request: ArkAssetSearchRequest):
    result = ark_asset_service.search(request)

    return success_response(data=result)


@ark_asset_router.get(
    "/{asset_id}",
    response_model=ResponseApi[ArkAssetDetailResponse],
    summary="查询虚拟人像素材预处理状态",
)
def get_ark_asset(
    asset_id: str = Path(
        ...,
        pattern=r"^(?:asset|ast)-[A-Za-z0-9-]+$",
        max_length=100,
    ),
    project_name: str | None = Query(default=None, min_length=1, max_length=128),
    provider_code: AssetProviderCode = Query(default="volcengine"),
):
    result = ark_asset_service.get(
        asset_id,
        project_name=project_name,
        provider_code=provider_code,
    )

    return success_response(data=result)
