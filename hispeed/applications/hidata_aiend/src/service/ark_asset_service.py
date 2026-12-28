from collections.abc import Callable
from importlib import import_module
from typing import NoReturn

from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PortraitAsset,
    PortraitAssetProviderClient,
    PortraitAssetProviderError,
)
from applications.hidata_aiend.src.schema.ark_asset_schema import (
    ArkAssetCreateRequest,
    ArkAssetCreateResponse,
    ArkAssetDetailResponse,
    ArkAssetSearchRequest,
    ArkAssetSearchResponse,
    AssetProviderCode,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


def _load_client_factory(
    module_path: str,
    attribute_name: str,
    *,
    factory_method: str | None = None,
) -> Callable[[], PortraitAssetProviderClient]:
    try:
        client_class = getattr(import_module(module_path), attribute_name)
    except ModuleNotFoundError as exc:
        raise BusinessException(
            message=f"素材Provider依赖未安装：{module_path} ({exc.name})",
            status_code=503,
            code=503,
        ) from exc

    if factory_method:
        return getattr(client_class, factory_method)
    return client_class


class ArkAssetService:
    """调用已注册虚拟人像素材提供方的 AIEND 内部业务层。"""

    def __init__(
        self,
        client_factory: Callable[[], PortraitAssetProviderClient] | None = None,
        oasis_client_factory: Callable[[], PortraitAssetProviderClient] | None = None,
        ecloud_client_factory: Callable[[], PortraitAssetProviderClient] | None = None,
    ) -> None:
        self.client_factory = client_factory
        self.oasis_client_factory = oasis_client_factory
        self.ecloud_client_factory = ecloud_client_factory

    def _get_client(
        self,
        provider_code: AssetProviderCode,
    ) -> PortraitAssetProviderClient:
        if provider_code == "rayix":
            return _load_client_factory("applications.hidata_aiend.src.provider.rayix.rayix_assets_client", "RayixAssetApiClient")()
        if provider_code == "oasis":
            factory = self.oasis_client_factory or _load_client_factory(
                "applications.hidata_aiend.src.provider.oasis.oas_assets_client",
                "OasAssetApiClient",
            )
            return factory()
        if provider_code == "ecloud":
            factory = self.ecloud_client_factory or _load_client_factory(
                "applications.hidata_aiend.src.provider.ecloud.ec_assets_client",
                "EcloudAssetApiClient",
                factory_method="from_settings",
            )
            return factory()

        factory = self.client_factory or _load_client_factory(
            "applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_assets_client",
            "ArkAssetApiClient",
        )
        return factory()

    @staticmethod
    def _raise_business_error(exc: PortraitAssetProviderError) -> NoReturn:
        raise BusinessException(
            message=exc.message,
            status_code=exc.status_code,
            code=exc.status_code,
        ) from exc

    def create(self, request: ArkAssetCreateRequest) -> ArkAssetCreateResponse:
        """提交图片素材，不在HTTP请求内轮询异步预处理结果。"""
        try:
            asset_id = self._get_client(request.provider_code).create_asset(
                group_id=request.group_id,
                source_url=request.source_url,
                name=request.name,
                asset_type="Image",
                project_name=request.project_name,
            )
        except PortraitAssetProviderError as exc:
            self._raise_business_error(exc)
        except ValueError as exc:
            raise BusinessException(message=str(exc), status_code=422) from exc

        return ArkAssetCreateResponse(asset_id=asset_id)

    @staticmethod
    def _build_detail(asset: PortraitAsset) -> ArkAssetDetailResponse:
        return ArkAssetDetailResponse(
            asset_id=asset.id,
            group_id=asset.group_id,
            name=asset.name,
            asset_type=asset.asset_type,
            status=asset.status,
            project_name=asset.project_name,
            error_code=asset.error_code,
            error_message=asset.error_message,
            create_time=asset.create_time,
            update_time=asset.update_time,
        )

    def get(
        self,
        asset_id: str,
        *,
        project_name: str | None = None,
        provider_code: AssetProviderCode = "volcengine",
    ) -> ArkAssetDetailResponse:
        """查询图片素材的远端预处理状态和失败原因。"""
        try:
            asset = self._get_client(provider_code).get_asset(
                asset_id,
                project_name=project_name,
            )
        except PortraitAssetProviderError as exc:
            self._raise_business_error(exc)
        except ValueError as exc:
            raise BusinessException(message=str(exc), status_code=422) from exc

        return self._build_detail(asset)

    def search(self, request: ArkAssetSearchRequest) -> ArkAssetSearchResponse:
        """按固定组和完整稳定名称查找素材，用于非幂等提交恢复。"""
        try:
            page = self._get_client(request.provider_code).list_assets(
                group_ids=[request.group_id],
                name=request.name,
                statuses=["Active", "Processing", "Failed"],
                group_type="AIGC",
                page_number=1,
                page_size=10,
                project_name=request.project_name,
            )
        except PortraitAssetProviderError as exc:
            self._raise_business_error(exc)
        except ValueError as exc:
            raise BusinessException(message=str(exc), status_code=422) from exc

        exact_items = [
            self._build_detail(asset)
            for asset in page.items
            if asset.group_id == request.group_id and asset.name == request.name
        ]

        return ArkAssetSearchResponse(
            items=exact_items,
            total_count=len(exact_items),
        )


ark_asset_service = ArkAssetService()
