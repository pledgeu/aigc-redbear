import os
from pathlib import Path
from typing import Any

import pytest
import yaml

os.environ.setdefault("ALIBAILIAN_API_KEY", "test-api-key")
os.environ.setdefault(
    "ALIBAILIAN_ENDPOINT",
    "https://dashscope.aliyuncs.com/api/v1",
)

from applications.hidata_aiend.src.provider.alibailian.albl_client import (  # noqa: E402
    AlblClient,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_image import (  # noqa: E402
    AlblImage,
)
from applications.hidata_aiend.src.provider.alibailian.albl_task import (  # noqa: E402
    AlblTaskClient,
)
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_video import (  # noqa: E402
    AlblVideo,
)
from applications.hidata_aiend.src.schema.image_schema import (  # noqa: E402
    ImageGenerateRequest,
)
from applications.hidata_aiend.src.schema.provider_schema import (  # noqa: E402
    ProviderContext,
)
from applications.hidata_aiend.src.schema.video_schema import (  # noqa: E402
    VideoGenerateRequest,
)
from applications.hidata_aiend.src.utils.exception import (  # noqa: E402
    BusinessException,
)

IMAGE_MODELS = {
    "qwen-image-3-0": "ALIBAILIAN_QWEN_IMAGE_3_0_MODEL",
    "qwen-image-3-0-pro": "ALIBAILIAN_QWEN_IMAGE_3_0_PRO_MODEL",
    "z-image-turbo": "ALIBAILIAN_Z_IMAGE_TURBO_MODEL",
    "vidu-image": "ALIBAILIAN_VIDU_MODEL",
    "vidu2-fast": "ALIBAILIAN_VIDU2_FAST_MODEL",
    "vidu2-pro": "ALIBAILIAN_VIDU2_PRO_MODEL",
    "vidu3-fast": "ALIBAILIAN_VIDU3_FAST_MODEL",
}

VIDEO_MODELS = {
    "kling-v3": "ALIBAILIAN_KELING_VIDEO_3_0_MODEL",
    "kling-v3-omni": "ALIBAILIAN_KELING_OMNI_3_0_MODEL",
    "wan2-2-animate-mix": "ALIBAILIAN_WAN2_2_ANIMATE_MIX_MODEL",
}


def make_context(model_code: str, model_id: str | None = None) -> ProviderContext:
    return ProviderContext(
        provider_code="alibailian",
        model_code=model_code,
        model_id=model_id or model_code,
    )


def test_all_audited_models_are_registered() -> None:
    project_root = Path(__file__).resolve().parents[3]
    config = yaml.safe_load(
        (project_root / "tests" / "fixtures" / "legacy-model.yaml").read_text(encoding="utf-8")
    )
    registered_images = config["models"]["image"]["alibailian"]
    registered_videos = config["models"]["video"]["alibailian"]

    for model_code, model_env in IMAGE_MODELS.items():
        assert registered_images[model_code] == {"model_env": model_env}
    for model_code, model_env in VIDEO_MODELS.items():
        assert registered_videos[model_code] == {"model_env": model_env}


@pytest.mark.parametrize("model_code", sorted(IMAGE_MODELS))
def test_image_builders_use_official_request_envelope(model_code: str) -> None:
    images = (
        ["https://example.com/reference.png"] if model_code.startswith("vidu") else []
    )
    request = ImageGenerateRequest(
        model=f"alibailian/{model_code}",
        prompt="A paper city at night",
        images=images,
    )
    builder = AlblImage.MODEL_BUILDERS[model_code]

    payload = builder.build_params(request, make_context(model_code))

    assert set(payload) == {"model", "input", "parameters"}
    assert payload["model"] == model_code
    assert payload["input"]["messages"][0]["role"] == "user"
    assert isinstance(payload["parameters"], dict)


def test_image_generate_submits_and_normalizes_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_run(path: str, payload: dict[str, Any], **kwargs: Any):
        captured.update(path=path, payload=payload, kwargs=kwargs)
        return (
            {
                "request_id": "request-image-1",
                "output": {
                    "task_id": "task-image-1",
                    "task_status": "SUCCEEDED",
                    "results": [{"url": "https://example.com/result.png"}],
                },
            },
            "task-image-1",
        )

    monkeypatch.setattr(
        "applications.hidata_aiend.src.provider.alibailian.albl_image.albl_image."
        "albl_task_client.run",
        fake_run,
    )
    result = AlblImage().generate(
        ImageGenerateRequest(
            model="alibailian/qwen-image-3-0",
            prompt="A paper city at night",
        ),
        make_context("qwen-image-3-0", "qwen-image-3.0"),
    )

    assert captured["path"] == "/services/aigc/image-generation/generation"
    assert captured["payload"]["model"] == "qwen-image-3.0"
    assert result.images == [{"url": "https://example.com/result.png"}]
    assert result.provider_task_id == "task-image-1"


def test_z_image_uses_synchronous_request_and_normalizes_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(method=method, path=path, kwargs=kwargs)
        return {
            "request_id": "request-z-image-1",
            "output": {
                "choices": [
                    {
                        "message": {
                            "content": [{"image": "https://example.com/z-image.png"}]
                        }
                    }
                ]
            },
        }

    monkeypatch.setattr(
        "applications.hidata_aiend.src.provider.alibailian.albl_image.albl_image."
        "albl_client.request",
        fake_request,
    )
    result = AlblImage().generate(
        ImageGenerateRequest(
            model="alibailian/z-image-turbo",
            prompt="A paper city at night",
        ),
        make_context("z-image-turbo", "z-image-turbo"),
    )

    assert captured["method"] == "POST"
    assert captured["path"] == "/services/aigc/multimodal-generation/generation"
    assert "headers" not in captured["kwargs"]
    assert result.images == [{"url": "https://example.com/z-image.png"}]
    assert result.provider_task_id is None


@pytest.mark.parametrize(
    ("model_code", "video_request", "expected_path"),
    [
        (
            "kling-v3",
            VideoGenerateRequest(model="alibailian/kling-v3", prompt="A running cat"),
            "/services/aigc/video-generation/video-synthesis",
        ),
        (
            "kling-v3-omni",
            VideoGenerateRequest(
                model="alibailian/kling-v3-omni", prompt="A running cat"
            ),
            "/services/aigc/video-generation/video-synthesis",
        ),
        (
            "wan2-2-animate-mix",
            VideoGenerateRequest(
                model="alibailian/wan2-2-animate-mix",
                prompt="Replace the character",
                images=[{"url": "https://example.com/person.png"}],
                videos=["https://example.com/action.mp4"],
            ),
            "/services/aigc/image2video/video-synthesis",
        ),
    ],
)
def test_http_video_models_dispatch_to_documented_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    model_code: str,
    video_request: VideoGenerateRequest,
    expected_path: str,
) -> None:
    captured: dict[str, Any] = {}

    def fake_run(path: str, payload: dict[str, Any], **kwargs: Any):
        captured.update(path=path, payload=payload, kwargs=kwargs)
        return (
            {
                "request_id": "request-video-1",
                "output": {
                    "task_id": "task-video-1",
                    "task_status": "SUCCEEDED",
                    "video_url": "https://example.com/result.mp4",
                },
            },
            "task-video-1",
        )

    monkeypatch.setattr(
        "applications.hidata_aiend.src.provider.alibailian.albl_video.albl_video."
        "albl_task_client.run",
        fake_run,
    )
    result = AlblVideo().generate(video_request, make_context(model_code))

    assert captured["path"] == expected_path
    assert set(captured["payload"]) == {"model", "input", "parameters"}
    assert result.videos == [{"url": "https://example.com/result.mp4"}]
    assert result.provider_task_id == "task-video-1"


def test_task_client_creates_then_polls_documented_task_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    responses = iter(
        [
            {"output": {"task_id": "task-1", "task_status": "PENDING"}},
            {
                "output": {
                    "task_id": "task-1",
                    "task_status": "SUCCEEDED",
                    "video_url": "https://example.com/result.mp4",
                }
            },
        ]
    )

    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        calls.append((method, path, kwargs))
        return next(responses)

    monkeypatch.setattr(
        "applications.hidata_aiend.src.provider.alibailian.albl_task."
        "albl_client.request",
        fake_request,
    )
    monkeypatch.setattr(
        "applications.hidata_aiend.src.provider.alibailian.albl_task.time.sleep",
        lambda _: None,
    )

    result, task_id = AlblTaskClient().run(
        "/services/aigc/video-generation/video-synthesis",
        {"model": "test", "input": {}, "parameters": {}},
    )

    assert task_id == "task-1"
    assert result["output"]["task_status"] == "SUCCEEDED"
    assert calls[0][2]["headers"] == {"X-DashScope-Async": "enable"}
    assert calls[1][:2] == ("GET", "/tasks/task-1")


def test_client_preserves_safe_model_permission_error() -> None:
    with pytest.raises(BusinessException) as exc_info:
        AlblClient._raise_response_error(
            403,
            {
                "code": "ModelAccessDenied",
                "message": "The model has not been activated",
                "request_id": "request-denied-1",
            },
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.code == 403
    assert "The model has not been activated" in exc_info.value.message
