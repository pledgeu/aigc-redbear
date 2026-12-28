import requests

from applications.hidata_backend.hidata_common_backend.src.config.ark_asset_aiend_client import (
    ArkAssetAiendClient,
    ArkAssetAiendClientError,
)
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    reset_request_id,
    set_request_id,
)


class StubResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self.payload = payload
        self.ok = 200 <= status_code < 300

    def json(self) -> dict:
        return self.payload


def test_create_asset_calls_internal_endpoint_without_retry(monkeypatch) -> None:
    calls: list[dict] = []

    def fake_post(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        return StubResponse(
            200,
            {
                "code": 200,
                "message": "操作成功",
                "success": True,
                "data": {
                    "asset_id": "asset-20260821080000-abcde",
                    "status": "Processing",
                },
            },
        )

    monkeypatch.setattr(requests, "post", fake_post)
    client = ArkAssetAiendClient(base_url="http://127.0.0.1:8000/")
    payload = {
        "group_id": "group-20260819180101-mvj8b",
        "source_url": "https://oss.example.com/portrait.jpg",
        "name": "portrait",
        "project_name": "default",
    }

    token = set_request_id("common-to-aiend")
    try:
        result = client.create_asset(payload)
    finally:
        reset_request_id(token)

    assert result == {
        "asset_id": "asset-20260821080000-abcde",
        "status": "Processing",
    }
    assert len(calls) == 1
    assert calls[0]["args"][0] == (
        "http://127.0.0.1:8000/hidata_aiend_ark_assets/create"
    )
    assert calls[0]["kwargs"]["json"] == payload
    assert calls[0]["kwargs"]["headers"]["X-Request-ID"] == "common-to-aiend"


def test_create_asset_timeout_is_not_retried(monkeypatch) -> None:
    call_count = 0

    def fake_post(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        raise requests.ReadTimeout("timeout")

    monkeypatch.setattr(requests, "post", fake_post)
    client = ArkAssetAiendClient(base_url="http://127.0.0.1:8000")

    try:
        client.create_asset({})
    except ArkAssetAiendClientError as exc:
        assert exc.error_code == "AIEND_ARK_ASSET_READ_TIMEOUT"
    else:
        raise AssertionError("超时必须转换成ArkAssetAiendClientError")

    assert call_count == 1


def test_get_asset_validates_detail_response(monkeypatch) -> None:
    captured: dict = {}

    def fake_get(*args, **kwargs):
        captured.update({"args": args, "kwargs": kwargs})
        return StubResponse(
            200,
            {
                "code": 200,
                "message": "操作成功",
                "success": True,
                "data": {
                    "asset_id": "asset-20260821080000-abcde",
                    "group_id": "group-20260819180101-mvj8b",
                    "name": "portrait",
                    "asset_type": "Image",
                    "status": "Active",
                    "project_name": "default",
                    "error_code": None,
                    "error_message": None,
                },
            },
        )

    monkeypatch.setattr(requests, "get", fake_get)
    client = ArkAssetAiendClient(base_url="http://127.0.0.1:8000")

    result = client.get_asset(
        "asset-20260821080000-abcde",
        "default",
        "oasis",
    )

    assert result["status"] == "Active"
    assert captured["args"][0].endswith(
        "/hidata_aiend_ark_assets/asset-20260821080000-abcde"
    )
    assert captured["kwargs"]["params"] == {
        "project_name": "default",
        "provider_code": "oasis",
    }


def test_search_assets_returns_validated_items(monkeypatch) -> None:
    def fake_post(*args, **kwargs):
        return StubResponse(
            200,
            {
                "code": 200,
                "message": "操作成功",
                "success": True,
                "data": {
                    "items": [
                        {
                            "asset_id": "asset-20260821080000-abcde",
                            "group_id": "group-20260819180101-mvj8b",
                            "name": "portrait",
                            "asset_type": "Image",
                            "status": "Processing",
                            "project_name": "default",
                        }
                    ],
                    "total_count": 1,
                },
            },
        )

    monkeypatch.setattr(requests, "post", fake_post)
    client = ArkAssetAiendClient(base_url="http://127.0.0.1:8000")

    items = client.search_assets(
        {
            "group_id": "group-20260819180101-mvj8b",
            "name": "portrait",
            "project_name": "default",
        }
    )

    assert len(items) == 1
    assert items[0]["asset_id"] == "asset-20260821080000-abcde"
