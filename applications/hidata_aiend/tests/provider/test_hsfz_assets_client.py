import json
from datetime import UTC, datetime

import httpx
import pytest

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_assets_client import (
    ArkAssetApiClient,
    ArkAssetApiConfig,
    ArkAssetApiError,
)


def build_config() -> ArkAssetApiConfig:
    return ArkAssetApiConfig(
        endpoint="https://ark.cn-beijing.volcengineapi.com",
        access_key_id="test-ak",
        secret_access_key="test-sk",
        region="cn-beijing",
        project_name="default",
        timeout_seconds=10,
    )


def build_client(handler) -> ArkAssetApiClient:
    return ArkAssetApiClient(
        build_config(),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: datetime(2026, 8, 21, 8, 0, 0, tzinfo=UTC),
    )


def success_response(result: dict) -> dict:
    return {
        "ResponseMetadata": {"RequestId": "request-1"},
        "Result": result,
    }


def test_config_rejects_missing_iam_credentials() -> None:
    with pytest.raises(ArkAssetApiError, match="IAM访问凭证") as exc_info:
        ArkAssetApiConfig(
            endpoint="https://ark.cn-beijing.volcengineapi.com",
            access_key_id="",
            secret_access_key="",
        ).validated()

    assert exc_info.value.error_code == "ARK_ASSET_CREDENTIALS_MISSING"


def test_config_from_settings_does_not_supply_missing_defaults(monkeypatch) -> None:
    monkeypatch.setattr(settings, "HUOSHANFANGZHOU_ASSET_ENDPOINT", None)
    monkeypatch.setattr(settings, "HUOSHANYINQING_ACCESS_KEY_ID", None)
    monkeypatch.setattr(settings, "HUOSHANYINQING_SECRET_ACCESS_KEY", None)
    monkeypatch.setattr(settings, "HUOSHANFANGZHOU_ASSET_REGION", None)
    monkeypatch.setattr(settings, "HUOSHANFANGZHOU_ASSET_PROJECT_NAME", None)
    monkeypatch.setattr(settings, "HUOSHANFANGZHOU_ASSET_TIMEOUT_SECONDS", None)

    with pytest.raises(ArkAssetApiError, match="超时配置") as exc_info:
        ArkAssetApiConfig.from_settings()

    assert exc_info.value.error_code == "ARK_ASSET_INVALID_CONFIG"


def test_create_asset_sends_official_payload_and_signed_headers() -> None:
    captured_request: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_request
        captured_request = request

        return httpx.Response(
            200,
            json=success_response({"Id": "asset-20260821080000-abcde"}),
        )

    client = build_client(handler)
    asset_id = client.create_asset(
        group_id="group-20260819180101-mvj8b",
        source_url="https://oss.example.com/portrait.jpg?signature=abc",
        name="HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
    )

    assert asset_id == "asset-20260821080000-abcde"
    assert captured_request is not None
    assert captured_request.url.params["Action"] == "CreateAsset"
    assert captured_request.url.params["Version"] == "2024-01-01"
    assert json.loads(captured_request.content) == {
        "GroupId": "group-20260819180101-mvj8b",
        "URL": "https://oss.example.com/portrait.jpg?signature=abc",
        "Name": "HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
        "AssetType": "Image",
        "ProjectName": "default",
    }
    assert captured_request.headers["x-date"] == "20260821T080000Z"
    assert captured_request.headers["x-content-sha256"]
    assert captured_request.headers["authorization"].startswith("HMAC-SHA256 ")
    assert (
        "content-type;host;x-content-sha256;x-date"
        in (captured_request.headers["authorization"])
    )


def test_get_asset_preserves_failed_processing_reason() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=success_response(
                {
                    "Id": "asset-20260821080000-abcde",
                    "GroupId": "group-20260819180101-mvj8b",
                    "Name": "portrait",
                    "AssetType": "Image",
                    "Status": "Failed",
                    "ProjectName": "default",
                    "Error": {
                        "Code": "ContentRestricted",
                        "Message": "restricted",
                    },
                }
            ),
        )

    asset = build_client(handler).get_asset("asset-20260821080000-abcde")

    assert asset.status == "Failed"
    assert asset.error_code == "ContentRestricted"
    assert asset.error_message == "restricted"


def test_list_assets_uses_fixed_group_and_name_filters() -> None:
    captured_payload: dict | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_payload
        captured_payload = json.loads(request.content)

        return httpx.Response(
            200,
            json=success_response(
                {
                    "Items": [],
                    "TotalCount": 0,
                    "PageNumber": 1,
                    "PageSize": 100,
                }
            ),
        )

    page = build_client(handler).list_assets(
        group_ids=["group-20260819180101-mvj8b"],
        name="HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
        statuses=["Active", "Processing"],
    )

    assert page.total_count == 0
    assert captured_payload is not None
    assert captured_payload["Filter"] == {
        "GroupType": "AIGC",
        "GroupIds": ["group-20260819180101-mvj8b"],
        "Name": "HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-7F4A2D9C",
        "Statuses": ["Active", "Processing"],
    }


def test_response_metadata_error_is_not_treated_as_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ResponseMetadata": {
                    "RequestId": "request-auth",
                    "Error": {
                        "Code": "SignatureDoesNotMatch",
                        "Message": "raw provider details",
                    },
                }
            },
        )

    with pytest.raises(ArkAssetApiError, match="鉴权失败") as exc_info:
        build_client(handler).get_asset("asset-20260821080000-abcde")

    assert exc_info.value.error_code == "SignatureDoesNotMatch"
    assert exc_info.value.request_id == "request-auth"
    assert "raw provider details" not in str(exc_info.value)


def test_create_asset_timeout_is_not_automatically_retried() -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        raise httpx.ReadTimeout("timeout", request=request)

    with pytest.raises(ArkAssetApiError, match="响应超时") as exc_info:
        build_client(handler).create_asset(
            group_id="group-20260819180101-mvj8b",
            source_url="https://oss.example.com/portrait.jpg",
            name="portrait",
        )

    assert call_count == 1
    assert exc_info.value.error_code == "ARK_ASSET_READ_TIMEOUT"


def test_create_asset_rejects_blank_project_name_before_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("参数错误时不应发起HTTP请求")

    with pytest.raises(ValueError, match="project_name不能为空"):
        build_client(handler).create_asset(
            group_id="group-20260819180101-mvj8b",
            source_url="https://oss.example.com/portrait.jpg",
            name="portrait",
            project_name="   ",
        )
