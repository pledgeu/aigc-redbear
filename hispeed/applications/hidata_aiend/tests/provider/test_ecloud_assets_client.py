from types import SimpleNamespace

import pytest

from applications.hidata_aiend.src.provider.ecloud.ec_assets_client import (
    EcloudAssetApiClient,
)
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PortraitAssetProviderError,
)


class StubEcloudSdkClient:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = responses
        self.requests: list[tuple[str, object]] = []

    def create_asset(self, request):
        self.requests.append(("create_asset", request))
        return self.responses.pop(0)

    def get_asset(self, request):
        self.requests.append(("get_asset", request))
        return self.responses.pop(0)

    def list_assets(self, request):
        self.requests.append(("list_assets", request))
        return self.responses.pop(0)


def asset_body(**overrides) -> SimpleNamespace:
    values = {
        "asset_id": "asset-202608260001-abcde",
        "group_id": "group-202608260001-abcde",
        "asset_name": "portrait",
        "asset_type": "Image",
        "asset_url": "https://example.com/portrait.jpg",
        "status": "ACTIVE",
        "error_message": None,
        "created_time": "2026-08-26 01:00:00",
        "updated_time": "2026-08-26 01:01:00",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_create_asset_uses_official_sdk_models() -> None:
    sdk_client = StubEcloudSdkClient(
        [SimpleNamespace(state="OK", body="asset-202608260001-abcde")]
    )
    client = EcloudAssetApiClient(sdk_client)

    asset_id = client.create_asset(
        group_id="group-202608260001-abcde",
        source_url="https://oss.example.com/portrait.jpg",
        name="portrait",
    )

    assert asset_id == "asset-202608260001-abcde"
    action, request = sdk_client.requests[0]
    assert action == "create_asset"
    assert request.create_asset_body.group_id == "group-202608260001-abcde"
    assert request.create_asset_body.asset_name == "portrait"
    assert request.create_asset_body.asset_url == (
        "https://oss.example.com/portrait.jpg"
    )
    assert request.create_asset_body.asset_type == "Image"


def test_get_asset_maps_ecloud_status_to_common_contract() -> None:
    sdk_client = StubEcloudSdkClient(
        [SimpleNamespace(state="OK", body=asset_body(status="PROCESSING"))]
    )

    asset = EcloudAssetApiClient(sdk_client).get_asset("asset-202608260001-abcde")

    assert asset.status == "Processing"
    assert asset.asset_type == "Image"
    assert asset.group_id == "group-202608260001-abcde"
    _, request = sdk_client.requests[0]
    assert request.get_asset_path.asset_id == "asset-202608260001-abcde"


def test_list_assets_maps_filters_and_page() -> None:
    sdk_client = StubEcloudSdkClient(
        [
            SimpleNamespace(
                state="OK",
                body=SimpleNamespace(
                    data=[asset_body()],
                    total=1,
                ),
            )
        ]
    )

    page = EcloudAssetApiClient(sdk_client).list_assets(
        group_ids=["group-202608260001-abcde"],
        name="portrait",
        statuses=["Active", "Processing"],
        page_number=2,
        page_size=10,
    )

    assert page.total_count == 1
    assert page.items[0].status == "Active"
    _, request = sdk_client.requests[0]
    body = request.list_assets_body
    assert body.group_ids == ["group-202608260001-abcde"]
    assert body.asset_name == "portrait"
    assert body.statuses == ["ACTIVE", "PROCESSING"]
    assert body.page_no == 2
    assert body.page_size == 10


def test_api_error_is_not_treated_as_success() -> None:
    sdk_client = StubEcloudSdkClient(
        [
            SimpleNamespace(
                state="ERROR",
                error_code="InvalidParameter",
                request_id="request-1",
            )
        ]
    )

    with pytest.raises(
        PortraitAssetProviderError,
        match="移动云OpenAPI素材服务请求失败",
    ) as exc_info:
        EcloudAssetApiClient(sdk_client).create_asset(
            group_id="group-202608260001-abcde",
            source_url="https://oss.example.com/portrait.jpg",
            name="portrait",
        )

    assert exc_info.value.error_code == "InvalidParameter"
    assert exc_info.value.request_id == "request-1"


def test_missing_settings_raise_safe_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from applications.hidata_aiend.src.provider.ecloud import ec_assets_client

    monkeypatch.setattr(
        ec_assets_client.settings,
        "ECLOUD_ACCESS_KEY_ID",
        None,
        raising=False,
    )
    monkeypatch.setattr(
        ec_assets_client.settings,
        "ECLOUD_SECRET_KEY",
        None,
        raising=False,
    )
    monkeypatch.setattr(
        ec_assets_client.settings,
        "ECLOUD_POOL_ID",
        None,
        raising=False,
    )

    with pytest.raises(
        PortraitAssetProviderError,
        match="移动云OpenAPI素材服务配置不完整",
    ) as exc_info:
        EcloudAssetApiClient.from_settings()

    assert exc_info.value.error_code == "ECLOUD_ASSET_INVALID_CONFIG"
    assert exc_info.value.status_code == 500


def test_from_settings_uses_ecloud_access_key_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from applications.hidata_aiend.src.provider.ecloud import ec_assets_client

    captured: dict[str, str | None] = {}

    def fake_from_credentials(cls, **kwargs):
        del cls
        captured.update(kwargs)
        return "client"

    monkeypatch.setattr(
        ec_assets_client.settings,
        "ECLOUD_ACCESS_KEY_ID",
        "access-key-id",
        raising=False,
    )
    monkeypatch.setattr(
        ec_assets_client.settings,
        "ECLOUD_SECRET_KEY",
        "secret-key",
        raising=False,
    )
    monkeypatch.setattr(
        ec_assets_client.settings,
        "ECLOUD_POOL_ID",
        "CIDC-CORE-00",
        raising=False,
    )
    monkeypatch.setattr(
        EcloudAssetApiClient,
        "from_credentials",
        classmethod(fake_from_credentials),
    )

    result = EcloudAssetApiClient.from_settings()

    assert result == "client"
    assert captured == {
        "access_key": "access-key-id",
        "secret_key": "secret-key",
        "pool_id": "CIDC-CORE-00",
    }


def test_ecloud_asset_client_is_provider_isolated() -> None:
    module_path = __import__(
        EcloudAssetApiClient.__module__,
        fromlist=["__file__"],
    ).__file__

    assert module_path is not None
    with open(module_path, encoding="utf-8") as module_file:
        source = module_file.read()

    assert "provider.huoshanfangzhou" not in source
    assert "provider.oasis" not in source
    assert "provider.moma" not in source
