from types import SimpleNamespace

import pytest

from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.provider.wavespeed.ws_client import ws_client
from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_grok_imagine import (
    WsGrokImagineImage,
)
from applications.hidata_aiend.src.provider.wavespeed.ws_video.ws_grok_imagine import (
    ws_grok_video,
)
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.mark.parametrize(
    "code,images,path,expected",
    [
        (
            "ws-grok-image",
            [],
            "x-ai/grok-imagine-image/text-to-image",
            {"prompt": "snow", "aspect_ratio": "1:1", "output_format": "png"},
        ),
        (
            "ws-grok-image",
            ["https://example.com/a.png"],
            "x-ai/grok-imagine-image/edit",
            {"prompt": "snow", "image": "https://example.com/a.png"},
        ),
        (
            "ws-grok-image-quality",
            [],
            "x-ai/grok-imagine-image-quality/text-to-image",
            {
                "prompt": "snow",
                "resolution": "2k",
                "num_images": 2,
                "output_format": "png",
                "enable_base64_output": False,
                "aspect_ratio": "1:1",
            },
        ),
        (
            "ws-grok-image-quality",
            ["https://example.com/a.png", "https://example.com/b.png"],
            "x-ai/grok-imagine-image-quality/edit",
            {
                "prompt": "snow",
                "resolution": "2k",
                "num_images": 2,
                "output_format": "png",
                "enable_base64_output": False,
                "aspect_ratio": "auto",
                "images": ["https://example.com/a.png", "https://example.com/b.png"],
            },
        ),
    ],
)
def test_image_factory_submits_documented_endpoint_and_polls(
    monkeypatch, code, images, path, expected
):
    handler, context = image_factory.get_model("wavespeed/" + code)
    assert isinstance(handler, WsGrokImagineImage)
    calls = []

    def request(method, target, **kwargs):
        calls.append((method, target, kwargs))
        return {
            "data": {
                "id": "image-1",
                "status": "created" if method == "POST" else "completed",
                "outputs": []
                if method == "POST"
                else ["https://example.com/result.png"],
            }
        }

    monkeypatch.setattr(
        handler,
        "client",
        SimpleNamespace(
            request=request,
            _unwrap_data=ws_client._unwrap_data,
            TERMINAL_FAILURE_STATUSES=ws_client.TERMINAL_FAILURE_STATUSES,
        ),
    )
    options = {"size": "2k", "max_images": 2} if "quality" in code else {}
    job = handler.submit_job(
        ImageGenerateRequest(model=code, prompt="snow", images=images, **options),
        context,
    )
    assert job.state == "submitted"
    assert calls[0] == ("POST", path, {"json": expected})
    result = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert result.state == "completed"
    assert result.result["provider_name"] == "wavespeed"
    assert result.result["images"] == [{"url": "https://example.com/result.png"}]
    assert calls[1][:2] == ("GET", "predictions/image-1/result")


@pytest.mark.parametrize(
    "images,mode,extra",
    [
        ([], "text-to-video", {"aspect_ratio": "9:16"}),
        (
            [{"url": "https://example.com/a.png", "role": "first_frame"}],
            "image-to-video",
            {"image": "https://example.com/a.png"},
        ),
        (
            [{"url": "https://example.com/a.png", "role": "reference_image"}],
            "reference-to-video",
            {"images": ["https://example.com/a.png"]},
        ),
    ],
)
def test_video_factory_routes_modes_and_durable_polling(
    monkeypatch, images, mode, extra
):
    handler, context = video_factory.get_model("ws-grok-video")
    assert handler is ws_grok_video
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {
            "data": {
                "id": "video-1",
                "status": "processing" if method == "POST" else "completed",
                "outputs": ["https://example.com/result.mp4"],
            }
        }

    monkeypatch.setattr(ws_client, "request", request)
    job = handler.submit_job(
        VideoGenerateRequest(
            model="ws-grok-video",
            prompt="snow",
            images=images,
            duration=10,
            resolution="480p",
            ratio=None if images else "9:16",
        ),
        context,
    )
    assert calls[0] == (
        "POST",
        "x-ai/grok-imagine-video/" + mode,
        {"json": {"prompt": "snow", "duration": 10, "resolution": "480p", **extra}},
    )
    result = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert result.result["videos"] == [{"url": "https://example.com/result.mp4"}]
    assert calls[1][:2] == ("GET", "predictions/video-1/result")


@pytest.mark.parametrize(
    "options",
    [
        {"duration": 5},
        {"resolution": "1080p"},
        {"generate_audio": True},
        {"videos": ["https://example.com/v.mp4"]},
        {"images": [{"url": "https://example.com/a.png", "role": "last_frame"}]},
        {
            "images": [
                {"url": "https://example.com/a.png", "role": "first_frame"},
                {"url": "https://example.com/b.png"},
            ]
        },
        {"images": [{"url": "https://example.com/a.png"}] * 8},
    ],
)
def test_video_rejects_unsupported_before_submission(options):
    handler, context = video_factory.get_model("ws-grok-video")
    with pytest.raises(BusinessException):
        handler.submit_job(
            VideoGenerateRequest(model="ws-grok-video", prompt="snow", **options),
            context,
        )


@pytest.mark.parametrize(
    "code,options",
    [
        ("ws-grok-image", {"size": "2k"}),
        ("ws-grok-image", {"max_images": 2}),
        ("ws-grok-image", {"images": ["https://example.com/a.png"] * 2}),
        ("ws-grok-image-quality", {"size": "4k"}),
        ("ws-grok-image-quality", {"max_images": 5}),
        ("ws-grok-image-quality", {"images": ["https://example.com/a.png"] * 4}),
    ],
)
def test_image_rejects_unsupported_before_submission(code, options):
    handler, context = image_factory.get_model(code)
    with pytest.raises(BusinessException):
        handler.submit_job(
            ImageGenerateRequest(model=code, prompt="snow", **options), context
        )


@pytest.mark.parametrize(
    "family,code", [(image_factory, "ws-grok-image"), (video_factory, "ws-grok-video")]
)
def test_deleted_predictions_are_terminal(monkeypatch, family, code):
    handler, context = family.get_model(code)
    monkeypatch.setattr(
        ws_client,
        "request",
        lambda *a, **kw: {"data": {"id": "gone", "status": "deleted"}},
    )
    with pytest.raises(BusinessException) as error:
        handler.poll_job("gone", {}, context)
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "data",
    [
        {"id": "other", "status": "processing"},
        {"id": "video-1", "status": "completed", "outputs": ["file:///secret"]},
        {"id": "video-1", "status": "unknown"},
    ],
)
def test_video_does_not_accept_wrong_or_invalid_result(monkeypatch, data):
    handler, context = video_factory.get_model("ws-grok-video")
    monkeypatch.setattr(ws_client, "request", lambda *a, **kw: {"data": data})
    with pytest.raises(BusinessException):
        handler.poll_job("video-1", {}, context)
