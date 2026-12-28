from typing import Any

import pytest

from applications.hidata_aiend.src.provider.moma.mm_client import MmClient
from applications.hidata_aiend.src.provider.moma.mm_video.mm_seedance_2_0 import (
    MmSeedance20,
)
from applications.hidata_aiend.src.provider.moma.mm_video.mm_video import (
    MmVideo,
    mm_client,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def make_context() -> ProviderContext:
    return ProviderContext(
        provider_code="moma",
        model_code=MmSeedance20.model_code,
        model_id="doubao-seedance-2-0-provider-id",
    )


def test_seedance_20_maps_supported_parameters() -> None:
    request = VideoGenerateRequest(
        model=MmSeedance20.model_code,
        prompt="一艘纸船穿过雨夜",
        negative_prompt="避免文字和水印",
        resolution="1080p",
        ratio="16:9",
        duration=8,
        seed=42,
        generate_audio=True,
        watermark=False,
        return_last_frame=True,
        provider_options={
            "web_search": True,
            "callback_url": "https://example.com/moma/callback",
        },
    )

    params = MmSeedance20.build_params(request, make_context())

    assert params["model"] == "doubao-seedance-2-0-provider-id"
    assert params["content"][0]["text"] == (
        "一艘纸船穿过雨夜\n需要避免的内容：避免文字和水印"
    )
    assert params["resolution"] == "1080p"
    assert params["ratio"] == "16:9"
    assert params["duration"] == 8
    assert params["seed"] == 42
    assert params["generate_audio"] is True
    assert params["watermark"] is False
    assert params["return_last_frame"] is True
    assert params["tools"] == [{"type": "web_search"}]
    assert params["callback_url"] == "https://example.com/moma/callback"


@pytest.mark.parametrize(
    ("request_options", "message"),
    [
        ({"resolution": "2k"}, "分辨率"),
        ({"ratio": "2:1"}, "宽高比"),
        ({"duration": 3}, "时长"),
        ({"fps": 24}, "fps"),
        ({"guidance_scale": 5}, "guidance_scale"),
        ({"provider_options": {"unknown": True}}, "unknown"),
        (
            {"provider_options": {"callback_url": "ftp://example.com/callback"}},
            "callback_url",
        ),
    ],
)
def test_seedance_20_rejects_unsupported_parameters(
    request_options: dict[str, Any], message: str
) -> None:
    request = VideoGenerateRequest(
        model=MmSeedance20.model_code,
        prompt="一艘纸船穿过雨夜",
        **request_options,
    )

    with pytest.raises(BusinessException, match=message):
        MmSeedance20.build_params(request, make_context())


def test_client_avoids_duplicate_api_version_path() -> None:
    client = MmClient()
    client.endpoint = "https://example.com/api/v3"

    assert client._build_url("/api/v3/contents/generations/tasks") == (
        "https://example.com/api/v3/contents/generations/tasks"
    )


def test_video_submit_and_poll_maps_unified_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = iter(
        [
            {"id": "task-123"},
            {
                "id": "task-123",
                "status": "succeeded",
                "model": "doubao-seedance-2-0-provider-id",
                "created_at": 123456,
                "request_id": "request-123",
                "content": {
                    "video_url": "https://example.com/video.mp4",
                    "last_frame_url": "https://example.com/last-frame.png",
                },
                "usage": {"total_tokens": 12},
            },
        ]
    )

    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return next(responses)

    monkeypatch.setattr(mm_client, "request", fake_request)
    provider = MmVideo()
    request = VideoGenerateRequest(
        model=MmSeedance20.model_code,
        prompt="一艘纸船穿过雨夜",
    )

    submitted = provider.submit_job(request, make_context())
    completed = provider.poll_job(submitted.provider_task_id, {}, make_context())

    assert submitted.provider_task_id == "task-123"
    assert completed.state == "completed"
    assert completed.result is not None
    assert completed.result["provider_name"] == "moma"
    assert completed.result["provider_request_id"] == "request-123"
    assert completed.result["videos"] == [
        {
            "url": "https://example.com/video.mp4",
            "last_frame_url": "https://example.com/last-frame.png",
        }
    ]
