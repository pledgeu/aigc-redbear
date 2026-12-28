from typing import Any

import pytest

from applications.hidata_aiend.src.provider.spacex_ai.sa_client import SaClient
from applications.hidata_aiend.src.provider.spacex_ai.sa_image.sa_grok_image import (
    SaGrokImage,
)
from applications.hidata_aiend.src.provider.spacex_ai.sa_image.sa_image import SaImage
from applications.hidata_aiend.src.provider.spacex_ai.sa_video.sa_grok_video import (
    SaGrokVideo,
)
from applications.hidata_aiend.src.provider.spacex_ai.sa_video.sa_video import SaVideo
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def image_context(model_code: str = "grok-image") -> ProviderContext:
    return ProviderContext(
        provider_code="spacex_ai",
        model_code=model_code,
        model_id="grok-imagine-image",
    )


def video_context() -> ProviderContext:
    return ProviderContext(
        provider_code="spacex_ai",
        model_code="grok-video",
        model_id="grok-imagine-video",
    )


def test_xai_image_maps_generation_parameters() -> None:
    request = ImageGenerateRequest(
        model="grok-image",
        prompt="星空下的雪山",
        ratio="adaptive",
        size="2k",
        max_images=2,
    )

    path, params = SaGrokImage.build_params(request, image_context())

    assert path == "/images/generations"
    assert params == {
        "model": "grok-imagine-image",
        "prompt": "星空下的雪山",
        "response_format": "url",
        "n": 2,
        "aspect_ratio": "auto",
        "resolution": "2k",
    }


def test_xai_image_maps_multi_image_edit() -> None:
    request = ImageGenerateRequest(
        model="grok-image-quality",
        prompt="将主体放在公园里",
        images=["https://example.com/a.png", "https://example.com/b.png"],
        ratio="19.5:9",
    )

    path, params = SaImage._build_request_params(
        request, image_context("grok-image-quality")
    )

    assert path == "/images/edits"
    assert params["images"] == [
        {"type": "image_url", "url": "https://example.com/a.png"},
        {"type": "image_url", "url": "https://example.com/b.png"},
    ]
    assert params["aspect_ratio"] == "19.5:9"


def test_xai_video_routes_reference_and_edit_modes() -> None:
    reference_request = VideoGenerateRequest(
        model="grok-video",
        prompt="让角色走上舞台",
        images=[
            {"url": "https://example.com/person.png", "role": "reference_image"},
            {"url": "https://example.com/shirt.png", "role": "reference_image"},
        ],
        duration=10,
        resolution="720p",
    )
    path, params = SaGrokVideo.build_params(reference_request, video_context())
    assert path == "/videos/generations"
    assert params["reference_images"] == [
        {"url": "https://example.com/person.png"},
        {"url": "https://example.com/shirt.png"},
    ]

    edit_request = VideoGenerateRequest(
        model="grok-video",
        prompt="增加雨景",
        videos=["https://example.com/source.mp4"],
        provider_options={"mode": "edit"},
    )
    path, params = SaGrokVideo.build_params(edit_request, video_context())
    assert path == "/videos/edits"
    assert params["video"] == {"url": "https://example.com/source.mp4"}


def test_xai_reference_video_rejects_duration_over_ten_seconds() -> None:
    request = VideoGenerateRequest(
        model="grok-video",
        prompt="参考角色生成视频",
        images=[{"url": "https://example.com/person.png"}],
        duration=11,
    )

    with pytest.raises(BusinessException, match="不能超过10秒"):
        SaGrokVideo.build_params(request, video_context())


def test_xai_client_avoids_duplicate_v1_path() -> None:
    client = SaClient()
    client.endpoint = "https://api.x.ai/v1"

    assert client._build_url("/v1/images/generations") == (
        "https://api.x.ai/v1/images/generations"
    )


def test_xai_video_response_is_normalized() -> None:
    response: dict[str, Any] = {
        "status": "done",
        "model": "grok-imagine-video",
        "progress": 100,
        "video": {
            "url": "https://example.com/result.mp4",
            "duration": 8,
            "respect_moderation": True,
        },
        "usage": {"cost_in_usd_ticks": 500000000},
    }

    result = SaVideo._build_response(response, "request-123", video_context())

    assert result.provider_task_id == "request-123"
    assert result.videos[0]["duration"] == 8
    assert result.provider_metadata["progress"] == 100
