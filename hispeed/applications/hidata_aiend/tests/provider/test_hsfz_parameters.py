import json

import pytest

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_audio.hsfz_audio import (
    HsfzAudio,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_audio.hsfz_seed_icl_2_0 import (
    HsfzSeedICL20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_audio.hsfz_seed_tts_2_0 import (
    HsfzSeedTTS20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_image import (
    HsfzImage,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_0_lite import (
    HsfzSeedream50Lite,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_text.hsfz_text import (
    HsfzText,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0 import (
    HsfzSeedance20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0_fast import (
    HsfzSeedance20Fast,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0_mini import (
    HsfzSeedance20Mini,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_5 import (
    HsfzSeedance25,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_video import (
    HsfzVideo,
)
from applications.hidata_aiend.src.schema.audio_schema import AudioGenerateRequest
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.text_schema import TextGenerateRequest
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def make_context(model_code: str) -> ProviderContext:
    return ProviderContext(
        provider_code="huoshanfangzhou",
        model_code=model_code,
        model_id=model_code,
    )


def test_seed_21_rejects_logprobs_in_thinking_mode() -> None:
    request = TextGenerateRequest(
        model="doubao-seed-2-1-pro",
        prompt="测试",
        thinking=True,
        logprobs=True,
        top_logprobs=3,
    )

    with pytest.raises(BusinessException, match="深度思考模式不支持"):
        HsfzText._build_request_params(
            request,
            make_context("doubao-seed-2-1-pro"),
        )


def test_seedream_50_maps_documented_options() -> None:
    request = ImageGenerateRequest(
        model="doubao-seedream-5-0-lite",
        prompt="A research infographic",
        output_format="png",
        max_images=3,
        provider_options={
            "optimize_prompt_options": {"mode": "fast"},
            "tools": [{"type": "web_search"}],
        },
    )

    params = HsfzSeedream50Lite.build_params(
        request,
        make_context("doubao-seedream-5-0-lite"),
    )

    assert params["output_format"] == "png"
    assert params["sequential_image_generation"] == "auto"
    assert params["sequential_image_generation_options"] == {"max_images": 3}
    assert params["optimize_prompt_options"] == {"mode": "fast"}
    assert params["tools"] == [{"type": "web_search"}]


def test_seedream_50_converts_nested_options_for_ark_sdk() -> None:
    params = HsfzImage._build_sdk_params(
        {
            "optimize_prompt_options": {"mode": "fast"},
            "sequential_image_generation_options": {"max_images": 2},
            "tools": [{"type": "web_search"}],
        }
    )

    assert params["optimize_prompt_options"].mode == "fast"
    assert params["sequential_image_generation_options"].max_images == 2
    assert params["tools"][0].type == "web_search"


def test_seedream_50_rejects_unsupported_guidance_scale() -> None:
    request = ImageGenerateRequest(
        model="doubao-seedream-5-0-lite",
        prompt="测试",
        guidance_scale=5,
    )

    with pytest.raises(BusinessException, match="不支持guidance_scale"):
        HsfzSeedream50Lite.build_params(
            request,
            make_context("doubao-seedream-5-0-lite"),
        )


@pytest.mark.parametrize(
    "provider_options",
    [
        {"optimize_prompt": True},
        {"optimize_prompt_options": {"mode": "unknown"}},
        {"tools": [{"type": "image_search"}]},
    ],
)
def test_seedream_50_rejects_undocumented_options(
    provider_options: dict[str, object],
) -> None:
    request = ImageGenerateRequest(
        model="doubao-seedream-5-0-lite",
        prompt="A research infographic",
        provider_options=provider_options,
    )

    with pytest.raises(BusinessException):
        HsfzSeedream50Lite.build_params(
            request,
            make_context("doubao-seedream-5-0-lite"),
        )


@pytest.mark.parametrize(
    "handler",
    [
        HsfzSeedance20,
        HsfzSeedance20Fast,
        HsfzSeedance20Mini,
        HsfzSeedance25,
    ],
)
def test_seedance_20_maps_callback_url(handler: type) -> None:
    request = VideoGenerateRequest(
        model=handler.model_code,
        prompt="A paper city at night",
        provider_options={
            "callback_url": "https://example.com/ark/video-callback",
        },
    )

    params = handler.build_params(
        request,
        make_context(handler.model_code),
    )

    assert params["callback_url"] == "https://example.com/ark/video-callback"


def test_seedance_20_rejects_invalid_callback_url() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance20.model_code,
        prompt="A paper city at night",
        provider_options={"callback_url": "ftp://example.com/callback"},
    )

    with pytest.raises(BusinessException, match="callback_url"):
        HsfzSeedance20.build_params(
            request,
            make_context(HsfzSeedance20.model_code),
        )


@pytest.mark.parametrize(
    "handler",
    [HsfzSeedance20, HsfzSeedance20Fast, HsfzSeedance20Mini, HsfzSeedance25],
)
def test_video_provider_dispatches_full_options_to_model_handler(handler: type) -> None:
    request = VideoGenerateRequest(
        model=handler.model_code,
        prompt="清晨城市公园的固定机位延时摄影",
        negative_prompt="文字与品牌标志",
        resolution="480p",
        ratio="adaptive",
        duration=4,
        seed=20260817,
        generate_audio=True,
        watermark=True,
        return_last_frame=True,
        provider_options={
            "web_search": True,
            "safety_identifier": "stage-7-video-test",
            "execution_expires_after": 3600,
            "priority": 0,
        },
    )

    params = HsfzVideo._build_request_params(
        request,
        make_context(handler.model_code),
    )

    assert params["model"] == handler.model_code
    assert params["resolution"] == "480p"
    assert params["ratio"] == "adaptive"
    assert params["duration"] == 4
    assert params["generate_audio"] is True
    assert params["watermark"] is True
    assert params["return_last_frame"] is True
    assert params["tools"] == [{"type": "web_search"}]
    assert params["priority"] == 0


@pytest.mark.parametrize(
    "handler",
    [HsfzSeedance20, HsfzSeedance20Fast, HsfzSeedance20Mini, HsfzSeedance25],
)
def test_seedance_rejects_camera_fixed_for_text_to_video(handler: type) -> None:
    request = VideoGenerateRequest(
        model=handler.model_code,
        prompt="固定机位测试",
        provider_options={"camera_fixed": True},
    )

    with pytest.raises(BusinessException, match="仅支持图生视频"):
        handler.build_params(request, make_context(handler.model_code))


@pytest.mark.parametrize("handler", [HsfzSeedance20Fast, HsfzSeedance20Mini])
def test_seedance_fast_and_mini_reject_1080p(handler: type) -> None:
    request = VideoGenerateRequest(
        model=handler.model_code,
        prompt="测试",
        resolution="1080p",
    )

    with pytest.raises(BusinessException, match="不支持分辨率"):
        handler.build_params(request, make_context(handler.model_code))


def test_seedance_mini_rejects_frames() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance20Mini.model_code,
        prompt="测试",
        provider_options={"frames": 97},
    )

    with pytest.raises(BusinessException, match="不支持以下Provider参数"):
        HsfzSeedance20Mini.build_params(
            request,
            make_context(HsfzSeedance20Mini.model_code),
        )


def test_seedance_25_supports_virtual_portrait_asset_reference() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance25.model_code,
        prompt="A product presenter waves to the camera",
        images=[
            {
                "url": "https://oss.example.com/non-person-reference.png",
                "role": "reference_image",
            },
            {
                "url": "asset://asset-20260825174046-dbqxk",
                "role": "reference_image",
            },
        ],
        videos=["https://oss.example.com/reference.mp4"],
        audios=["https://oss.example.com/reference.mp3"],
        resolution="720p",
        ratio="16:9",
        duration=5,
        seed=20260831,
        generate_audio=True,
        watermark=False,
        return_last_frame=True,
        provider_options={
            "execution_expires_after": 3600,
            "priority": 1,
            "safety_identifier": "seedance-25-portrait-test",
        },
    )

    params = HsfzVideo._build_request_params(
        request,
        make_context(HsfzSeedance25.model_code),
    )

    assert params["model"] == HsfzSeedance25.model_code
    assert params["content"] == [
        {
            "type": "text",
            "text": "A product presenter waves to the camera",
        },
        {
            "type": "image_url",
            "image_url": {"url": "https://oss.example.com/non-person-reference.png"},
            "role": "reference_image",
        },
        {
            "type": "image_url",
            "image_url": {"url": "asset://asset-20260825174046-dbqxk"},
            "role": "reference_image",
        },
        {
            "type": "video_url",
            "video_url": {"url": "https://oss.example.com/reference.mp4"},
            "role": "reference_video",
        },
        {
            "type": "audio_url",
            "audio_url": {"url": "https://oss.example.com/reference.mp3"},
            "role": "reference_audio",
        },
    ]
    assert params["resolution"] == "720p"
    assert params["ratio"] == "16:9"
    assert params["duration"] == 5
    assert params["seed"] == 20260831
    assert params["generate_audio"] is True
    assert params["watermark"] is False
    assert params["return_last_frame"] is True
    assert params["execution_expires_after"] == 3600
    assert params["priority"] == 1
    assert params["safety_identifier"] == "seedance-25-portrait-test"


def test_seedance_25_accepts_4k_resolution() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance25.model_code,
        prompt="A cinematic city fly-through",
        resolution="4k",
        duration=5,
    )

    params = HsfzSeedance25.build_params(
        request,
        make_context(HsfzSeedance25.model_code),
    )

    assert params["resolution"] == "4k"


def test_seedance_25_accepts_longer_duration_and_more_references() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance25.model_code,
        prompt="A long product showcase using many authorized references",
        images=[
            {
                "url": f"https://oss.example.com/reference-{index}.png",
                "role": "reference_image",
            }
            for index in range(30)
        ],
        videos=[
            f"https://oss.example.com/reference-{index}.mp4" for index in range(10)
        ],
        audios=[
            f"https://oss.example.com/reference-{index}.mp3" for index in range(10)
        ],
        resolution="720p",
        ratio="16:9",
        duration=30,
    )

    params = HsfzSeedance25.build_params(
        request,
        make_context(HsfzSeedance25.model_code),
    )

    assert params["duration"] == 30
    assert len(params["content"]) == 51
    assert (
        sum(item.get("role") == "reference_image" for item in params["content"]) == 30
    )
    assert (
        sum(item.get("role") == "reference_video" for item in params["content"]) == 10
    )
    assert (
        sum(item.get("role") == "reference_audio" for item in params["content"]) == 10
    )


def test_seedance_25_rejects_duration_over_30_seconds() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance25.model_code,
        prompt="A video that is too long",
        duration=31,
    )

    with pytest.raises(BusinessException, match="4 到 30 秒"):
        HsfzSeedance25.build_params(
            request,
            make_context(HsfzSeedance25.model_code),
        )


def test_seedance_25_omits_camera_fixed_for_reference_to_video() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance25.model_code,
        prompt="Use an authorized portrait asset as a reference",
        images=[
            {
                "url": "asset://asset-20260825174046-dbqxk",
                "role": "reference_image",
            }
        ],
        provider_options={"camera_fixed": True},
    )

    params = HsfzSeedance25.build_params(
        request,
        make_context(HsfzSeedance25.model_code),
    )

    assert "camera_fixed" not in params


@pytest.mark.parametrize("handler", [HsfzSeedTTS20, HsfzSeedICL20])
def test_voice_v3_accepts_documented_bidirectional_audio_options(handler: type) -> None:
    request = AudioGenerateRequest(
        model=handler.model_code,
        text="你好，火山方舟。",
        speaker="test-speaker",
        output_format="opus",
        sample_rate=48000,
    )

    payload, native_format, sample_rate, _ = handler.build_session_params(request)
    body = json.loads(payload.decode("utf-8"))

    assert native_format == "ogg_opus"
    assert sample_rate == 48000
    assert body["req_params"]["audio_params"]["format"] == "ogg_opus"
    assert body["req_params"]["audio_params"]["sample_rate"] == 48000


@pytest.mark.parametrize("handler", [HsfzSeedTTS20, HsfzSeedICL20])
def test_voice_provider_dispatches_to_model_specific_handler(handler: type) -> None:
    request = AudioGenerateRequest(
        model=handler.model_code,
        text="你好，火山方舟。",
        speaker="test-speaker",
        output_format="opus",
        sample_rate=48000,
    )

    payload, native_format, sample_rate, _ = HsfzAudio._build_session_payload(
        request,
        make_context(handler.model_code),
    )
    body = json.loads(payload.decode("utf-8"))

    assert native_format == "ogg_opus"
    assert sample_rate == 48000
    assert body["req_params"]["speaker"] == "test-speaker"


@pytest.mark.parametrize("handler", [HsfzSeedTTS20, HsfzSeedICL20])
@pytest.mark.parametrize(
    "request_options",
    [
        {"output_format": "wav"},
        {"sample_rate": 44100},
    ],
)
def test_voice_v3_rejects_unsupported_bidirectional_audio_options(
    handler: type,
    request_options: dict[str, object],
) -> None:
    request = AudioGenerateRequest(
        model=handler.model_code,
        text="你好，火山方舟。",
        speaker="test-speaker",
        **request_options,
    )

    with pytest.raises(BusinessException):
        handler.build_session_params(request)
