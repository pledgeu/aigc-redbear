from pathlib import Path
from typing import Any

import pytest
import yaml

from applications.hidata_aiend.src.provider.keling.kl_client import KlClient, kl_client
from applications.hidata_aiend.src.provider.keling.kl_image.kl_image import KlImage
from applications.hidata_aiend.src.provider.keling.kl_image.kl_image_3_0 import (
    KlImage30,
)
from applications.hidata_aiend.src.provider.keling.kl_video.kl_video import KlVideo
from applications.hidata_aiend.src.provider.keling.kl_video.kl_video_3_0 import (
    KlVideo30,
)
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def make_context(model_code: str, model_id: str) -> ProviderContext:
    return ProviderContext(
        provider_code="keling",
        model_code=model_code,
        model_id=model_id,
    )


def test_keling_client_maps_insufficient_balance() -> None:
    with pytest.raises(BusinessException, match="余额不足") as exc_info:
        KlClient._raise_response_error(429, {"message": "Account balance not enough"})

    assert exc_info.value.status_code == 402


def test_image_30_maps_official_parameters() -> None:
    request = ImageGenerateRequest(
        model="kling-image-3-0",
        prompt="A cinematic city",
        negative_prompt="blur",
        size="2k",
        max_images=3,
        watermark=True,
        provider_options={
            "callback_url": "https://example.com/kling/image-callback",
            "external_task_id": "image-job-1",
            "element_list": [{"element_id": 123}],
        },
    )

    params = KlImage30.build_params(
        request,
        make_context("kling-image-3-0", "kling-v3"),
    )

    assert params == {
        "model_name": "kling-v3",
        "prompt": "A cinematic city",
        "negative_prompt": "blur",
        "resolution": "2k",
        "n": 3,
        "aspect_ratio": "16:9",
        "watermark_info": {"enabled": True},
        "callback_url": "https://example.com/kling/image-callback",
        "external_task_id": "image-job-1",
        "element_list": [{"element_id": 123}],
    }


def test_image_30_rejects_negative_prompt_for_image_to_image() -> None:
    request = ImageGenerateRequest(
        model="kling-image-3-0",
        prompt="Change the lighting",
        negative_prompt="blur",
        images=["https://example.com/reference.png"],
    )

    with pytest.raises(BusinessException, match="图生图不支持negative_prompt"):
        KlImage30.build_params(
            request,
            make_context("kling-image-3-0", "kling-v3"),
        )


def test_video_30_text_to_video_uses_turbo_contract() -> None:
    request = VideoGenerateRequest(
        model="kling-3-0",
        prompt="A train passes through the mountains",
        negative_prompt="camera shake",
        resolution="1080p",
        ratio="9:16",
        duration=15,
        watermark=True,
        provider_options={
            "callback_url": "https://example.com/kling/video-callback",
            "external_task_id": "video-job-1",
        },
    )

    path, params = KlVideo30.build_params(
        request,
        make_context("kling-3-0", "kling-3.0-turbo"),
    )

    assert path == "/text-to-video/kling-3.0-turbo"
    assert params == {
        "prompt": (
            "A train passes through the mountains\n需要避免的内容：camera shake"
        ),
        "settings": {
            "resolution": "1080p",
            "duration": 15,
            "aspect_ratio": "9:16",
        },
        "options": {
            "watermark_info": {"enabled": True},
            "callback_url": "https://example.com/kling/video-callback",
            "external_task_id": "video-job-1",
        },
    }
    assert "model_name" not in params
    assert "audio" not in params["settings"]
    assert "multi_shot" not in params["settings"]


def test_video_30_image_to_video_uses_first_frame_contract() -> None:
    request = VideoGenerateRequest(
        model="kling-3-0",
        prompt="The train starts moving",
        images=[
            {
                "url": "https://example.com/first-frame.png",
                "role": "first_frame",
            }
        ],
        resolution="720p",
        duration=10,
    )

    path, params = KlVideo30.build_params(
        request,
        make_context("kling-3-0", "kling-3.0-turbo"),
    )

    assert path == "/image-to-video/kling-3.0-turbo"
    assert params["contents"] == [
        {"type": "prompt", "text": "The train starts moving"},
        {"type": "first_frame", "url": "https://example.com/first-frame.png"},
    ]
    assert params["settings"] == {"resolution": "720p", "duration": 10}


@pytest.mark.parametrize(
    "request_options",
    [
        {"resolution": "4k"},
        {"generate_audio": True},
        {"provider_options": {"callback_url": "ftp://example.com/callback"}},
        {
            "images": [
                {"url": "https://example.com/first.png", "role": "first_frame"},
                {"url": "https://example.com/last.png", "role": "last_frame"},
            ]
        },
    ],
)
def test_video_30_rejects_unsupported_parameters(
    request_options: dict[str, Any],
) -> None:
    request = VideoGenerateRequest(
        model="kling-3-0",
        prompt="A train passes through the mountains",
        **request_options,
    )

    with pytest.raises(BusinessException):
        KlVideo30.build_params(
            request,
            make_context("kling-3-0", "kling-3.0-turbo"),
        )


def test_image_provider_maps_task_result(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if method == "POST":
            return {
                "code": 0,
                "request_id": "request-create",
                "data": {"task_id": "image-task-1", "task_status": "submitted"},
            }
        return {
            "code": 0,
            "request_id": "request-query",
            "data": {
                "task_id": "image-task-1",
                "task_status": "succeed",
                "created_at": 1_780_000_000_000,
                "updated_at": 1_780_000_001_000,
                "task_result": {
                    "images": [
                        {
                            "index": 0,
                            "url": "https://example.com/result.png",
                            "watermark_url": "https://example.com/watermark.png",
                        }
                    ]
                },
            },
        }

    monkeypatch.setattr(kl_client, "request", fake_request)
    result = KlImage().generate(
        ImageGenerateRequest(
            model="kling-image-3-0",
            prompt="A cinematic city",
        ),
        make_context("kling-image-3-0", "kling-v3"),
    )

    assert result.provider_task_id == "image-task-1"
    assert result.created == 1_780_000_000
    assert result.images[0]["url"] == "https://example.com/result.png"


def test_video_provider_maps_new_task_outputs(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if method == "POST":
            return {
                "code": 0,
                "request_id": "request-create",
                "data": {"id": "video-task-1", "status": "submitted"},
            }
        return {
            "code": 0,
            "request_id": "request-query",
            "data": [
                {
                    "id": "video-task-1",
                    "status": "succeeded",
                    "create_time": 1_780_000_000_000,
                    "update_time": 1_780_000_001_000,
                    "outputs": [
                        {
                            "type": "video",
                            "id": "output-1",
                            "url": "https://example.com/result.mp4",
                            "duration": "5",
                        }
                    ],
                    "billing": [{"charge_type": "unit", "amount": "10"}],
                }
            ],
        }

    monkeypatch.setattr(kl_client, "request", fake_request)
    result = KlVideo().generate(
        VideoGenerateRequest(
            model="kling-3-0",
            prompt="A train passes through the mountains",
        ),
        make_context("kling-3-0", "kling-3.0-turbo"),
    )

    assert result.provider_task_id == "video-task-1"
    assert result.created == 1_780_000_000
    assert result.videos[0]["url"] == "https://example.com/result.mp4"
    assert result.usage == {"billing": [{"charge_type": "unit", "amount": "10"}]}


def test_keling_models_are_registered() -> None:
    project_root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load(
        (project_root / "tests" / "fixtures" / "legacy-model.yaml").read_text(encoding="utf-8")
    )

    assert config["models"]["image"]["keling"]["kling-image-3-0"] == {
        "model_env": "KELING_IMAGE_3_0_MODEL",
    }
    assert config["models"]["video"]["keling"]["kling-3-0"] == {
        "model_env": "KELING_VIDEO_3_0_MODEL",
    }
