from typing import Any

import pytest

from applications.hidata_aiend.src.provider.wavespeed.ws_client import WsClient
from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_image import WsImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (402, {"message": "Insufficient balance"}, 402),
        (400, {"message": "Insufficient balance"}, 402),
        (200, {"code": 402, "message": "Insufficient balance"}, 402),
        (429, {"message": "Concurrency limit exceeded"}, 429),
        (401, {"message": "Invalid API key"}, 401),
    ],
)
def test_wavespeed_preserves_definitive_rejection_for_failover(status, payload, expected):
    with pytest.raises(BusinessException) as error:
        WsClient._raise_response_error(status, payload)
    assert error.value.status_code == expected


def make_context(model_code: str, model_id: str) -> ProviderContext:
    return ProviderContext(
        provider_code="wavespeed",
        model_code=model_code,
        model_id=model_id,
    )


def test_wavespeed_gpt_image_2_maps_documented_parameters() -> None:
    request = ImageGenerateRequest(
        model="gpt-image-2-text-to-image",
        prompt="高端产品摄影",
        ratio="16:9",
        size="4k",
        quality="high",
        output_format="jpeg",
    )
    context = make_context(
        "gpt-image-2-text-to-image", "openai/gpt-image-2/text-to-image"
    )

    params = WsImage._build_request_params(request, context)

    assert params == {
        "prompt": "高端产品摄影",
        "output_format": "jpeg",
        "enable_base64_output": False,
        "aspect_ratio": "16:9",
        "resolution": "4k",
        "quality": "high",
    }


def test_wavespeed_nano_banana_2_maps_search_parameters() -> None:
    request = ImageGenerateRequest(
        model="nano-banana-2-image-edit",
        prompt="替换图片中的文字",
        images=["https://example.com/source.png"],
        ratio="1:8",
        size="0.5k",
        provider_options={"enable_web_search": True, "enable_image_search": False},
    )
    context = make_context("nano-banana-2-image-edit", "google/nano-banana-2/edit")

    params = WsImage._build_request_params(request, context)

    assert params["images"] == ["https://example.com/source.png"]
    assert params["enable_web_search"] is True
    assert params["enable_image_search"] is False
    assert params["resolution"] == "0.5k"


def test_wavespeed_grok_2_uses_its_own_schema() -> None:
    request = ImageGenerateRequest(model="grok-2-image", prompt="未来城市")
    context = make_context("grok-2-image", "x-ai/grok-2-image")

    assert WsImage._build_request_params(request, context) == {
        "prompt": "未来城市",
        "num_images": 1,
        "enable_base64_output": False,
    }


def test_wavespeed_client_avoids_duplicate_api_version_path() -> None:
    client = WsClient()
    client.endpoint = "https://api.wavespeed.ai/api/v3"

    assert client._build_url("/api/v3/x-ai/grok-2-image") == (
        "https://api.wavespeed.ai/api/v3/x-ai/grok-2-image"
    )


def test_wavespeed_client_polls_until_completed(monkeypatch: Any) -> None:
    client = WsClient()
    responses = iter(
        [
            {
                "code": 200,
                "data": {
                    "id": "task-123",
                    "status": "created",
                    "urls": {"get": "https://api.wavespeed.ai/result/task-123"},
                },
            },
            {
                "code": 200,
                "data": {
                    "id": "task-123",
                    "status": "completed",
                    "outputs": ["https://example.com/result.png"],
                },
            },
        ]
    )

    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return next(responses)

    monkeypatch.setattr(client, "request", fake_request)

    result = client.run(
        "x-ai/grok-2-image", {"prompt": "未来城市"}, timeout=1, poll_interval=0
    )

    assert result["data"]["status"] == "completed"
