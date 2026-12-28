from typing import Any

import pytest

from applications.hidata_aiend.src.provider.oasis.oas_assets_client import (
    OasAssetApiClient,
)
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PortraitAssetProviderError,
)


class StubOasClient:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = responses
        self.requests: list[dict[str, Any]] = []

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        self.requests.append({"method": method, "path": path, **kwargs})
        return self.responses.pop(0)


def test_create_asset_uses_documented_oasis_payload() -> None:
    requester = StubOasClient([{"Id": "asset-202608250001-abcde"}])
    client = OasAssetApiClient(client=requester)

    asset_id = client.create_asset(
        group_id="group-202608250001-abcde",
        source_url="https://oss.example.com/portrait.jpg",
        name="portrait",
        project_name="default",
    )

    assert asset_id == "asset-202608250001-abcde"
    assert requester.requests == [
        {
            "method": "POST",
            "path": "/volcengine/ark/assets/CreateAsset",
            "json": {
                "GroupId": "group-202608250001-abcde",
                "Name": "portrait",
                "URL": "https://oss.example.com/portrait.jpg",
                "AssetType": "Image",
            },
        }
    ]


def test_get_asset_maps_oasis_detail() -> None:
    requester = StubOasClient(
        [
            {
                "Id": "asset-202608250001-abcde",
                "GroupId": "group-202608250001-abcde",
                "Name": "portrait",
                "URL": "https://oss.example.com/portrait.jpg",
                "Status": "Active",
                "CreateTime": "2026-08-25T01:00:00Z",
                "UpdateTime": "2026-08-25T01:01:00Z",
            }
        ]
    )

    asset = OasAssetApiClient(client=requester).get_asset(
        "asset-202608250001-abcde",
        project_name="default",
    )

    assert asset.status == "Active"
    assert asset.asset_type == "Image"
    assert asset.project_name == "default"
    assert asset.url == "https://oss.example.com/portrait.jpg"


def test_list_assets_uses_single_value_filter_and_filters_statuses_locally() -> None:
    requester = StubOasClient(
        [
            {
                "Items": [
                    {
                        "Id": "asset-202608250001-abcde",
                        "GroupId": "group-202608250001-abcde",
                        "Name": "portrait",
                        "AssetType": "Image",
                        "Status": "Active",
                    },
                    {
                        "Id": "asset-202608250002-abcde",
                        "GroupId": "group-202608250001-abcde",
                        "Name": "portrait",
                        "AssetType": "Image",
                        "Status": "Failed",
                    },
                ],
                "TotalCount": 2,
                "PageNumber": 1,
                "PageSize": 10,
            }
        ]
    )
    client = OasAssetApiClient(client=requester)

    page = client.list_assets(
        group_ids=["group-202608250001-abcde"],
        name="portrait",
        statuses=["Active", "Processing"],
        page_number=1,
        page_size=10,
    )

    assert [asset.id for asset in page.items] == ["asset-202608250001-abcde"]
    assert requester.requests[0]["json"]["Filter"] == {
        "GroupId": "group-202608250001-abcde",
        "Name": "portrait",
    }


def test_invalid_oasis_response_is_rejected() -> None:
    client = OasAssetApiClient(client=StubOasClient([{"Id": "invalid"}]))

    with pytest.raises(PortraitAssetProviderError, match="未返回有效Asset ID"):
        client.create_asset(
            group_id="group-202608250001-abcde",
            source_url="https://oss.example.com/portrait.jpg",
            name="portrait",
        )


def test_oasis_asset_client_does_not_import_huoshanfangzhou() -> None:
    module_path = __import__(
        OasAssetApiClient.__module__,
        fromlist=["__file__"],
    ).__file__

    assert module_path is not None
    with open(module_path, encoding="utf-8") as module_file:
        source = module_file.read()

    assert "provider.huoshanfangzhou" not in source
