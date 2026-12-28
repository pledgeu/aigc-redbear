import pytest

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.minimax.mx_client import mx_h3_client
from applications.hidata_aiend.src.provider.minimax.mx_video.mx_h3 import MxH3
from applications.hidata_aiend.src.provider.minimax.mx_video.mx_video import MxVideo
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture
def context() -> ProviderContext:
    return ProviderContext(
        provider_code="minimax",
        model_code="minimax-h3",
        model_id="MiniMax-H3",
    )


def test_h3_client_uses_configured_minimax_credentials() -> None:
    assert mx_h3_client.endpoint == str(settings.MINIMAX_ENDPOINT).rstrip("/")
    assert mx_h3_client.api_key == str(settings.MINIMAX_API_KEY).strip()


def test_text_to_video_defaults(context: ProviderContext) -> None:
    request = VideoGenerateRequest(model="minimax-h3", prompt="A running fox")

    params = MxH3.build_params(request, context)

    assert params == {
        "model": "MiniMax-H3",
        "content": [{"type": "text", "text": "A running fox"}],
        "resolution": "2K",
        "duration": 5,
        "ratio": "16:9",
    }


def test_official_optional_parameters_are_mapped(context: ProviderContext) -> None:
    request = VideoGenerateRequest(
        model="minimax-h3",
        prompt="A city at night",
        resolution="768P",
        duration=15,
        ratio="9:16",
        watermark=False,
        provider_options={"callback_url": "https://example.com/minimax/callback"},
    )

    params = MxH3.build_params(request, context)

    assert params["resolution"] == "768P"
    assert params["duration"] == 15
    assert params["ratio"] == "9:16"
    assert params["aigc_watermark"] is False
    assert params["callback_url"] == "https://example.com/minimax/callback"


def test_reference_audio_allows_adaptive_ratio(context: ProviderContext) -> None:
    request = VideoGenerateRequest(
        model="minimax-h3",
        prompt="Follow the rhythm",
        audios=["https://example.com/reference.mp3"],
        ratio="adaptive",
    )

    params = MxH3.build_params(request, context)

    assert params["ratio"] == "adaptive"
    assert params["content"][1] == {
        "type": "audio_url",
        "audio_url": {"url": "https://example.com/reference.mp3"},
        "role": "reference_audio",
    }


def test_frame_mode_forces_adaptive_ratio(context: ProviderContext) -> None:
    request = VideoGenerateRequest(
        model="minimax-h3",
        prompt="Animate the frame",
        images=[
            {
                "url": "https://example.com/first.png",
                "role": "first_frame",
            }
        ],
        ratio="16:9",
    )

    params = MxH3.build_params(request, context)

    assert params["ratio"] == "adaptive"


@pytest.mark.parametrize(
    ("request_data", "message"),
    [
        ({"resolution": "1080p"}, "resolution must be 768P or 2K"),
        (
            {"provider_options": {"unknown": True}},
            "does not support provider options: unknown",
        ),
        (
            {"provider_options": {"callback_url": "not-a-url"}},
            "callback_url must be a valid HTTP or HTTPS URL",
        ),
    ],
)
def test_invalid_parameters_are_rejected(
    context: ProviderContext,
    request_data: dict[str, object],
    message: str,
) -> None:
    request = VideoGenerateRequest(
        model="minimax-h3",
        prompt="A test prompt",
        **request_data,
    )

    with pytest.raises(BusinessException, match=message):
        MxH3.build_params(request, context)


def test_generate_maps_official_usage_fields(
    context: ProviderContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = VideoGenerateRequest(
        model="minimax-h3",
        prompt="A test prompt",
        images=[{"url": "https://example.com/reference.png"}],
    )
    monkeypatch.setattr(
        "applications.hidata_aiend.src.provider.minimax.mx_video.mx_video."
        "mx_h3_client.request",
        lambda *args, **kwargs: {"task_id": "task-1"},
    )
    monkeypatch.setattr(
        MxVideo,
        "_poll",
        lambda self, task_id: {
            "id": task_id,
            "model": "MiniMax-H3",
            "status": "succeeded",
            "created_at": 123,
            "updated_at": 456,
            "content": {"url": "https://example.com/result.mp4"},
            "resolution": "2K",
            "duration": 5,
            "ratio": "adaptive",
            "task_type": "video_generation",
            "modality": "video",
            "usage": {
                "total_seconds": 8,
                "input_seconds": 3,
                "output_seconds": 5,
                "input_image_count": 1,
                "input_audio_seconds": 2,
                "total_tokens": 30,
                "prompt_tokens": 10,
                "completion_tokens": 20,
            },
        },
    )

    response = MxVideo().generate(request, context)

    assert response.usage == {
        "input_video_duration": 3,
        "output_video_duration": 5,
        "total_seconds": 8,
        "image_count": 1,
        "input_audio_duration": 2,
        "total_tokens": 30,
        "prompt_tokens": 10,
        "completion_tokens": 20,
    }
    assert response.provider_metadata["modality"] == "video"
    assert response.provider_metadata["updated_at"] == 456
