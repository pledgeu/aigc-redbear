import pytest
from pydantic import ValidationError

from applications.hidata_aiend.src.controller.ark_asset_controller import (
    ark_asset_router,
)
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PortraitAsset as ArkAsset,
    PortraitAssetPage as ArkAssetPage,
    PortraitAssetProviderError as ArkAssetApiError,
)
from applications.hidata_aiend.src.schema.ark_asset_schema import (
    ArkAssetCreateRequest,
    ArkAssetSearchRequest,
)
from applications.hidata_aiend.src.service.ark_asset_service import ArkAssetService
from applications.hidata_aiend.src.utils.exception import BusinessException


class StubArkAssetClient:
    def __init__(
        self,
        *,
        asset: ArkAsset | None = None,
        error: ArkAssetApiError | None = None,
    ) -> None:
        self.asset = asset
        self.error = error
        self.create_arguments: dict | None = None
        self.get_arguments: dict | None = None
        self.list_arguments: dict | None = None

    def create_asset(self, **kwargs) -> str:
        self.create_arguments = kwargs

        if self.error is not None:
            raise self.error

        return "asset-20260821080000-abcde"

    def get_asset(self, asset_id: str, *, project_name: str | None = None) -> ArkAsset:
        self.get_arguments = {
            "asset_id": asset_id,
            "project_name": project_name,
        }

        if self.error is not None:
            raise self.error
        if self.asset is None:
            raise AssertionError("测试未提供素材响应")

        return self.asset

    def list_assets(self, **kwargs) -> ArkAssetPage:
        self.list_arguments = kwargs

        if self.error is not None:
            raise self.error

        items = (self.asset,) if self.asset is not None else ()

        return ArkAssetPage(
            items=items,
            total_count=len(items),
            page_number=1,
            page_size=10,
        )


def build_create_request() -> ArkAssetCreateRequest:
    return ArkAssetCreateRequest(
        group_id="group-20260819180101-mvj8b",
        source_url="https://oss.example.com/portrait.jpg?signature=abc",
        name="HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
        project_name="default",
    )


def test_create_submits_image_without_polling() -> None:
    client = StubArkAssetClient()
    service = ArkAssetService(client_factory=lambda: client)

    result = service.create(build_create_request())

    assert result.asset_id == "asset-20260821080000-abcde"
    assert result.status == "Processing"
    assert client.create_arguments == {
        "group_id": "group-20260819180101-mvj8b",
        "source_url": "https://oss.example.com/portrait.jpg?signature=abc",
        "name": "HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
        "asset_type": "Image",
        "project_name": "default",
    }
    assert client.get_arguments is None


def test_create_routes_oasis_provider_to_oasis_client() -> None:
    volcengine_client = StubArkAssetClient()
    oasis_client = StubArkAssetClient()
    service = ArkAssetService(
        client_factory=lambda: volcengine_client,
        oasis_client_factory=lambda: oasis_client,
    )
    request = build_create_request().model_copy(update={"provider_code": "oasis"})

    service.create(request)

    assert oasis_client.create_arguments is not None
    assert volcengine_client.create_arguments is None


def test_create_routes_ecloud_provider_to_ecloud_client() -> None:
    volcengine_client = StubArkAssetClient()
    ecloud_client = StubArkAssetClient()
    service = ArkAssetService(
        client_factory=lambda: volcengine_client,
        ecloud_client_factory=lambda: ecloud_client,
    )
    request_data = build_create_request().model_dump()
    request_data["provider_code"] = "ecloud"
    request = ArkAssetCreateRequest.model_validate(request_data)

    service.create(request)

    assert ecloud_client.create_arguments is not None
    assert volcengine_client.create_arguments is None


def test_get_preserves_remote_failed_reason() -> None:
    client = StubArkAssetClient(
        asset=ArkAsset(
            id="asset-20260821080000-abcde",
            group_id="group-20260819180101-mvj8b",
            name="portrait",
            asset_type="Image",
            status="Failed",
            project_name="default",
            error_code="ContentRestricted",
            error_message="restricted",
        )
    )
    service = ArkAssetService(client_factory=lambda: client)

    result = service.get(
        "asset-20260821080000-abcde",
        project_name="default",
    )

    assert result.status == "Failed"
    assert result.error_code == "ContentRestricted"
    assert result.error_message == "restricted"


def test_provider_error_becomes_safe_business_error() -> None:
    client = StubArkAssetClient(
        error=ArkAssetApiError(
            "火山方舟素材服务鉴权失败",
            error_code="SignatureDoesNotMatch",
            status_code=502,
            request_id="provider-request-id",
        )
    )
    service = ArkAssetService(client_factory=lambda: client)

    with pytest.raises(BusinessException) as exc_info:
        service.create(build_create_request())

    assert exc_info.value.message == "火山方舟素材服务鉴权失败"
    assert exc_info.value.status_code == 502
    assert "SignatureDoesNotMatch" not in exc_info.value.message
    assert "provider-request-id" not in exc_info.value.message


def test_create_request_rejects_non_https_source_url() -> None:
    with pytest.raises(ValidationError, match="公共可访问的HTTPS地址"):
        ArkAssetCreateRequest(
            group_id="group-20260819180101-mvj8b",
            source_url="http://oss.example.com/portrait.jpg",
            name="portrait",
        )


def test_ark_asset_routes_are_registered() -> None:
    route_paths = {route.path for route in ark_asset_router.routes}

    assert "/hidata_aiend_ark_assets/create" in route_paths
    assert "/hidata_aiend_ark_assets/search" in route_paths
    assert "/hidata_aiend_ark_assets/{asset_id}" in route_paths


def test_search_uses_exact_recovery_filters() -> None:
    asset = ArkAsset(
        id="asset-20260821080000-abcde",
        group_id="group-20260819180101-mvj8b",
        name="HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
        asset_type="Image",
        status="Processing",
        project_name="default",
    )
    client = StubArkAssetClient(asset=asset)
    service = ArkAssetService(client_factory=lambda: client)
    request = ArkAssetSearchRequest(
        group_id=asset.group_id,
        name=asset.name,
        project_name="default",
    )

    result = service.search(request)

    assert result.total_count == 1
    assert result.items[0].asset_id == asset.id
    assert client.list_arguments == {
        "group_ids": [asset.group_id],
        "name": asset.name,
        "statuses": ["Active", "Processing", "Failed"],
        "group_type": "AIGC",
        "page_number": 1,
        "page_size": 10,
        "project_name": "default",
    }
