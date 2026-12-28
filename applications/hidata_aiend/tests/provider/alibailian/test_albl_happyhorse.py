import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

os.environ.setdefault("ALIBAILIAN_API_KEY", "test-api-key")
os.environ.setdefault(
    "ALIBAILIAN_ENDPOINT",
    "https://dashscope.aliyuncs.com/api/v1",
)

from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_video import (  # noqa: E402
    AlblVideo,
)
from applications.hidata_aiend.src.schema.provider_schema import (  # noqa: E402
    ProviderContext,
)
from applications.hidata_aiend.src.schema.video_schema import (  # noqa: E402
    VideoGenerateRequest,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,  # noqa: E402
)


def make_context(model_code: str) -> ProviderContext:
    return ProviderContext(
        provider_code="alibailian",
        model_code=model_code,
        model_id=model_code.replace("-1-", "-1."),
    )


def test_happyhorse_11_text_to_video_supports_480p() -> None:
    request = VideoGenerateRequest(
        model="happyhorse-1-1-t2v",
        prompt="A paper city at night",
        resolution="480P",
        ratio="21:9",
        duration=15,
        seed=7,
        watermark=True,
    )

    params = AlblVideo._build_request_params(
        request,
        make_context("happyhorse-1-1-t2v"),
    )

    assert params == {
        "model": "happyhorse-1.1-t2v",
        "prompt": "A paper city at night",
        "resolution": "480P",
        "ratio": "21:9",
        "duration": 15,
        "seed": 7,
        "watermark": True,
    }


def test_happyhorse_10_rejects_480p() -> None:
    request = VideoGenerateRequest(
        model="happyhorse-1-0-t2v",
        prompt="A paper city at night",
        resolution="480p",
    )

    with pytest.raises(
        BusinessException,
        match="Only HappyHorse 1.1 models support 480P resolution",
    ):
        AlblVideo._build_request_params(
            request,
            make_context("happyhorse-1-0-t2v"),
        )


@pytest.mark.parametrize(
    "request_data",
    [
        {"negative_prompt": "blur"},
        {"provider_options": {"prompt_extend": True}},
    ],
)
def test_undocumented_parameters_are_rejected(
    request_data: dict[str, object],
) -> None:
    request = VideoGenerateRequest(
        model="happyhorse-1-1-t2v",
        prompt="A paper city at night",
        **request_data,
    )

    with pytest.raises(BusinessException):
        AlblVideo._build_request_params(
            request,
            make_context("happyhorse-1-1-t2v"),
        )


def test_image_to_video_uses_first_frame_media() -> None:
    request = VideoGenerateRequest(
        model="happyhorse-1-1-i2v",
        prompt="The cat starts running",
        images=[
            {
                "url": "https://example.com/first.png",
                "role": "first_frame",
            }
        ],
        resolution="480p",
        duration=3,
    )

    params = AlblVideo._build_request_params(
        request,
        make_context("happyhorse-1-1-i2v"),
    )

    assert params["media"] == [
        {"type": "first_frame", "url": "https://example.com/first.png"}
    ]
    assert "ratio" not in params


def test_video_edit_maps_audio_setting() -> None:
    request = VideoGenerateRequest(
        model="happyhorse-1-0-video-edit",
        prompt="Change the clothing",
        videos=["https://example.com/input.mp4"],
        images=[{"url": "https://example.com/clothing.png"}],
        resolution="1080p",
        provider_options={"audio_setting": "origin"},
    )

    params = AlblVideo._build_request_params(
        request,
        make_context("happyhorse-1-0-video-edit"),
    )

    assert params["media"] == [
        {"type": "video", "url": "https://example.com/input.mp4"},
        {
            "type": "reference_image",
            "url": "https://example.com/clothing.png",
        },
    ]
    assert params["audio_setting"] == "origin"


def test_nested_results_video_url_is_mapped() -> None:
    context = make_context("happyhorse-1-1-t2v")
    response = SimpleNamespace(
        output={
            "task_id": "task-1",
            "task_status": "SUCCEEDED",
            "results": {"video_url": "https://example.com/result.mp4"},
            "submit_time": "2026-08-17 12:00:00.000",
        },
        request_id="request-1",
        usage={"video_duration": 5},
    )

    result = AlblVideo._build_response(response, context, "task-1")

    assert result.videos == [{"url": "https://example.com/result.mp4"}]
    assert result.provider_request_id == "request-1"
    assert result.usage == {"video_duration": 5}


def test_happyhorse_10_t2v_is_registered() -> None:
    project_root = Path(__file__).resolve().parents[3]
    config = yaml.safe_load(
        (project_root / "tests" / "fixtures" / "legacy-model.yaml").read_text(encoding="utf-8")
    )

    assert config["models"]["video"]["alibailian"]["happyhorse-1-0-t2v"] == {
        "model_env": "ALIBAILIAN_HAPPYHORSE_1_0_T2V_MODEL",
    }
