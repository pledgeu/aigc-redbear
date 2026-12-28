import json

import httpx
import pytest

from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PortraitAsset,
    PortraitAssetProviderError,
)
from applications.hidata_aiend.src.provider.rayix.rayix_assets_client import (
    RayixAssetApiClient,
)
from applications.hidata_aiend.src.provider.rayix.rayix_video import RayixSeedance20, RayixVideo
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest


def test_create_uses_native_contract_once():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.path == "/rxai/open/ark/v3/visual/assets"
        assert dict(request.url.params) == {
            "Action": "CreateAsset",
            "Version": "2024-01-01",
        }
        assert request.headers["Authorization"] == "Bearer secret-key"
        assert request.read().decode() == (
            '{"URL":"https://files.example/portrait.png",'
            '"Name":"portrait","AssetType":"Image","GroupId":11}'
        )
        return httpx.Response(200, json={"Result": {"Id": "ast-rayixid1"}})

    client = RayixAssetApiClient(
        endpoint="https://open-api.ruiyiqx.com/rxai/open",
        api_key="secret-key",
        transport=httpx.MockTransport(handler),
    )
    assert client.create_asset(
        group_id="11",
        source_url="https://files.example/portrait.png",
        name="portrait",
    ) == "ast-rayixid1"
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("response", "error_code"),
    [
        (httpx.Response(401, json={"message": "bad key"}), "RAYIX_ASSET_HTTP_401"),
        (httpx.Response(429, json={"message": "limited"}), "RAYIX_ASSET_HTTP_429"),
        (httpx.Response(500, json={"message": "down"}), "RAYIX_ASSET_HTTP_500"),
        (httpx.Response(200, json={"code": 9001, "message": "denied"}), "RAYIX_ASSET_BUSINESS_ERROR"),
        (httpx.Response(200, json={"Result": {}}), "RAYIX_ASSET_INVALID_RESPONSE"),
    ],
)
def test_create_normalizes_failures_without_secret(response, error_code):
    client = RayixAssetApiClient(
        endpoint="https://api.example/open",
        api_key="never-expose-me",
        transport=httpx.MockTransport(lambda request: response),
    )
    with pytest.raises(PortraitAssetProviderError) as caught:
        client.create_asset(
            group_id="11",
            source_url="https://files.example/private?signature=secret",
            name="portrait",
        )
    assert caught.value.error_code == error_code
    assert "never-expose-me" not in caught.value.message
    assert "signature=secret" not in caught.value.message


def test_missing_configuration_is_actionable():
    client = RayixAssetApiClient(endpoint="", api_key="")
    with pytest.raises(PortraitAssetProviderError, match="RAYIX_ENDPOINT"):
        client.create_asset(
            group_id="11",
            source_url="https://files.example/portrait.png",
            name="portrait",
        )


def test_non_json_and_timeout_do_not_retry_or_leak_source_url():
    calls = 0

    def invalid_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json")

    client = RayixAssetApiClient(
        endpoint="https://api.example/open",
        api_key="secret",
        transport=httpx.MockTransport(invalid_json),
    )
    with pytest.raises(PortraitAssetProviderError, match="非JSON"):
        client.create_asset(
            group_id="11",
            source_url="https://files.example/private?signature=secret",
            name="portrait",
        )

    def timeout(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("contains https://private.example/?token=secret")

    client = RayixAssetApiClient(
        endpoint="https://api.example/open",
        api_key="secret",
        transport=httpx.MockTransport(timeout),
    )
    with pytest.raises(PortraitAssetProviderError) as caught:
        client.create_asset(
            group_id="11",
            source_url="https://files.example/private?signature=secret",
            name="portrait",
        )
    assert calls == 1
    assert "token=secret" not in caught.value.message
    assert "signature=secret" not in caught.value.message


@pytest.mark.parametrize(
    "invalid_id",
    [True, 123, "asset-rayix-id", "https://example.invalid/ast-1"],
)
def test_create_rejects_non_ark_asset_ids(invalid_id):
    client = RayixAssetApiClient(
        endpoint="https://api.example/open",
        api_key="secret",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"Result": {"Id": invalid_id}},
            )
        ),
    )
    with pytest.raises(PortraitAssetProviderError) as caught:
        client.create_asset(
            group_id="11",
            source_url="https://files.example/portrait.png",
            name="portrait",
        )
    assert caught.value.error_code == "RAYIX_ASSET_INVALID_RESPONSE"


def test_provider_error_envelope_does_not_expose_remote_identifiers():
    client = RayixAssetApiClient(
        endpoint="https://api.example/open",
        api_key="secret",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "ResponseMetadata": {
                        "RequestId": "request-secret-marker",
                        "Error": {
                            "Code": "provider-secret-code",
                            "Message": "provider-secret-message",
                        },
                    }
                },
            )
        ),
    )
    with pytest.raises(PortraitAssetProviderError) as caught:
        client.create_asset(
            group_id="11",
            source_url="https://files.example/portrait.png",
            name="portrait",
        )
    assert caught.value.error_code == "RAYIX_ASSET_BUSINESS_ERROR"
    assert caught.value.request_id is None
    assert "secret" not in caught.value.message


def test_get_and_list_use_ark_actions_and_parse_assets():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        action = request.url.params["Action"]
        body = json.loads(request.read())
        item = {
            "Id": "ast-rayix1",
            "GroupId": 11,
            "Name": "portrait",
            "AssetType": "image",
            "URL": "https://files.example/portrait.png",
        }
        if action == "GetAsset":
            assert body == {"Id": "ast-rayix1"}
            return httpx.Response(200, json={"Result": item})
        assert action == "ListAssets"
        assert body == {"PageNo": 1, "PageSize": 10, "Keyword": "portrait"}
        return httpx.Response(
            200,
            json={
                "Result": {
                    "Assets": [item],
                    "Total": 1,
                    "PageNo": 1,
                    "PageSize": 10,
                }
            },
        )

    client = RayixAssetApiClient(
        endpoint="https://open-api.ruiyiqx.com/rxai/open",
        api_key="secret-key",
        transport=httpx.MockTransport(handler),
    )
    detail = client.get_asset("ast-rayix1")
    page = client.list_assets(
        group_ids=["11"],
        name="portrait",
        statuses=["Active", "Processing", "Failed"],
        page_size=10,
    )
    assert detail.status == "Active"
    assert page.items == (detail,)
    assert page.total_count == 1
    assert [request.url.params["Action"] for request in requests] == [
        "GetAsset",
        "ListAssets",
    ]


def test_get_rejects_mismatched_remote_identity():
    client = RayixAssetApiClient(
        endpoint="https://api.example/open",
        api_key="secret",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "Result": {
                        "Id": "ast-other",
                        "GroupId": 11,
                        "Name": "portrait",
                        "AssetType": "Image",
                        "Status": "Active",
                    }
                },
            )
        ),
    )
    with pytest.raises(PortraitAssetProviderError) as caught:
        client.get_asset("ast-rayix1")
    assert caught.value.error_code == "RAYIX_ASSET_IDENTITY_MISMATCH"




def test_rayix_seedance_preserves_native_asset_reference():
    request = VideoGenerateRequest(
        model="rayix-seedance-2-0",
        prompt="test",
        images=[{"url": "asset://ast-xlrphuqbru6p3xe4fc2uj9dbdg", "role": "reference_image"}],
        duration=4,
    )
    params = RayixSeedance20.build_params(
        request,
        ProviderContext(
            provider_code="rayix",
            model_code="rayix-seedance-2-0",
            model_id="doubao-seedance-2-0",
        ),
    )
    assert "images" not in params
    assert params["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "asset://ast-xlrphuqbru6p3xe4fc2uj9dbdg"},
        "role": "reference_image",
    }


def test_rayix_seedance_uses_native_content_for_public_references():
    request = VideoGenerateRequest(
        model="rayix-seedance-2-0",
        prompt="test",
        images=[
            {
                "url": "https://files.example/scene.png",
                "role": "reference_image",
            },
            {
                "url": "https://files.example/portrait.png",
                "role": "reference_image",
            },
        ],
        duration=4,
    )
    params = RayixSeedance20.build_params(
        request,
        ProviderContext(
            provider_code="rayix",
            model_code="rayix-seedance-2-0",
            model_id="doubao-seedance-2-0",
        ),
    )
    assert RayixVideo.PATH == "/ark/v3/contents/generations/tasks"
    assert "images" not in params and "prompt" not in params
    assert params["content"][1:] == [
        {"type": "image_url", "image_url": {"url": "https://files.example/scene.png"}, "role": "reference_image"},
        {"type": "image_url", "image_url": {"url": "https://files.example/portrait.png"}, "role": "reference_image"},
    ]


def test_list_filters_fuzzy_matches_without_changing_remote_pagination():
    def handler(request):
        assert json.loads(request.read()) == {"PageNo": 2, "PageSize": 10, "Keyword": "portrait"}
        items = [
            {"Id": "ast-other-group", "GroupId": 12, "Name": "portrait", "AssetType": "image"},
            {"Id": "ast-other-name", "GroupId": 11, "Name": "portrait-other", "AssetType": "image"},
            {"Id": "ast-match", "GroupId": 11, "Name": "portrait", "AssetType": "image"},
        ]
        return httpx.Response(200, json={"Result": {"Assets": items, "Total": 23, "PageNo": 2, "PageSize": 10}})

    client = RayixAssetApiClient(endpoint="https://api.example", api_key="test", transport=httpx.MockTransport(handler))
    page = client.list_assets(group_ids=["11"], name="portrait", page_number=2, page_size=10)
    assert [asset.id for asset in page.items] == ["ast-match"]
    assert (page.total_count, page.page_number) == (23, 2)






@pytest.mark.parametrize("role", ["first_frame", "last_frame", "reference_image"])
def test_asset_and_public_image_use_same_rayix_role(role):
    images = [{"url": "asset://ast-first", "role": "first_frame"}] if role == "last_frame" else []
    images.append({"url": "asset://ast-portrait", "role": role})
    request = VideoGenerateRequest(model="rayix-seedance-2-0", prompt="test", duration=4, images=images)
    params = RayixSeedance20.build_params(request, ProviderContext(provider_code="rayix", model_code="rayix-seedance-2-0", model_id="doubao-seedance-2-0"))
    assert params["content"][-1]["role"] == role


def test_error_diagnostics_keep_request_id_but_redact_credentials_and_signed_urls():
    payload = {"ResponseMetadata": {"RequestId": "request-123", "Error": {
        "Code": "quota_exhausted", "Message": "quota exhausted; source https://files.example/a?signature=private api_key=private-key Bearer other-secret"
    }}}
    client = RayixAssetApiClient(endpoint="https://api.example", api_key="private-key",
        transport=httpx.MockTransport(lambda _: httpx.Response(500, json=payload)))
    with pytest.raises(PortraitAssetProviderError) as caught:
        client.create_asset(group_id="11", source_url="https://files.example/a", name="portrait")
    assert caught.value.request_id == "request-123"
    assert "quota_exhausted" in caught.value.message
    for secret in ("private-key", "other-secret", "signature=private", "files.example"):
        assert secret not in caught.value.message
