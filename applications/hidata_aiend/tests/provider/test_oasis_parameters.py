from typing import Any

import pytest

from applications.hidata_aiend.src.provider.oasis.oas_client import OasClient
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_seedance_2_0 import (
    OasSeedance20,
)
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_video import (
    OasVideo,
    oas_client,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def make_context() -> ProviderContext:
    return ProviderContext(
        provider_code="oasis",
        model_code="oasis-seedance-2-0",
        model_id="doubao-seedance-2",
    )


def test_oasis_seedance_maps_openapi_parameters() -> None:
    request = VideoGenerateRequest(
        model="oasis-seedance-2-0",
        prompt="一只白兔在跳舞",
        images=[
            {
                "url": "https://example.com/first-frame.png",
                "role": "first_frame",
            }
        ],
        resolution="720p",
        ratio="9:16",
        generate_audio=True,
        seed=20231234,
        watermark=False,
        return_last_frame=True,
        provider_options={
            "camera_fixed": True,
            "callback_url": "https://example.com/oasis/callback",
            "execution_expires_after": 3600,
            "tools": [{"type": "web_search"}],
        },
    )

    params = OasSeedance20.build_native_params(request, make_context())

    assert params["model"] == "doubao-seedance-2"
    assert params["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "https://example.com/first-frame.png"},
        "role": "first_frame",
    }
    assert params["resolution"] == "720p"
    assert params["ratio"] == "9:16"
    assert params["generate_audio"] is True
    assert params["seed"] == 20231234
    assert params["camera_fixed"] is True
    assert params["callback_url"] == "https://example.com/oasis/callback"
    assert params["execution_expires_after"] == 3600
    assert params["tools"] == [{"type": "web_search"}]


@pytest.mark.parametrize(
    ("provider_options", "message"),
    [
        ({"callback_url": "ftp://example.com/callback"}, "callback_url"),
        ({"tools": []}, "tools"),
        ({"frames": 0}, "frames"),
        ({"service_tier": ""}, "service_tier"),
        ({"draft": "false"}, "draft"),
        ({"unknown": True}, "unknown"),
    ],
)
def test_oasis_seedance_rejects_invalid_provider_parameters(
    provider_options: dict[str, Any], message: str
) -> None:
    request = VideoGenerateRequest(
        model="oasis-seedance-2-0",
        prompt="一只白兔在跳舞",
        provider_options=provider_options,
    )

    with pytest.raises(BusinessException, match=message):
        OasSeedance20.build_params(request, make_context())


def test_oasis_t2v_preserves_camera_fixed() -> None:
    request = VideoGenerateRequest(
        model="oasis-seedance-2-0",
        prompt="一只白兔在跳舞",
        provider_options={"camera_fixed": True},
    )

    assert OasSeedance20.build_params(request, make_context())["metadata"]["camera_fixed"] is True


def test_oasis_client_avoids_duplicate_api_version_path() -> None:
    client = OasClient()
    client.endpoint = "https://api-token.airaphone.com/api/v3"

    assert client._build_url("/api/v3/contents/generations/tasks") == (
        "https://api-token.airaphone.com/api/v3/contents/generations/tasks"
    )


def test_oasis_client_distinguishes_auth_and_permission_failures() -> None:
    with pytest.raises(BusinessException) as auth_error:
        OasClient._raise_response_error(401, {})
    assert auth_error.value.status_code == 502
    assert "API Key" in auth_error.value.message

    with pytest.raises(BusinessException) as permission_error:
        OasClient._raise_response_error(403, {})
    assert permission_error.value.status_code == 403
    assert "模型权限" in permission_error.value.message


def test_oasis_poll_maps_complete_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "id": "task-123",
            "request_id": "request-123",
            "model": "doubao-seedance-2",
            "status": "succeeded",
            "created_at": 123456,
            "updated_at": 123999,
            "content": {
                "video_url": "https://example.com/video.mp4",
                "last_frame_url": "https://example.com/last-frame.png",
            },
            "usage": {"total_tokens": 100},
        }

    monkeypatch.setattr(oas_client, "request", fake_request)

    completed = OasVideo().poll_job("task-123", {}, make_context())

    assert completed.state == "completed"
    assert completed.result is not None
    assert completed.result["provider_request_id"] == "request-123"
    assert completed.result["videos"] == [
        {
            "url": "https://example.com/video.mp4",
            "last_frame_url": "https://example.com/last-frame.png",
        }
    ]
    assert completed.result["provider_metadata"]["updated_at"] == 123999


@pytest.mark.parametrize('images,create_path', [
    ([], '/v1/video/generations'),
    ([{'url': 'https://example.com/first.png', 'role': 'first_frame'}], '/api/v3/contents/generations/tasks'),
])
def test_synchronous_generate_keeps_submit_transport(monkeypatch, images, create_path):
    calls = []
    def request(method, path, **kwargs):
        calls.append((method, path))
        if method == 'POST':
            return {'id': 'same-task'}
        return {'status': 'completed', 'url': 'https://example.com/video.mp4'}
    monkeypatch.setattr(oas_client, 'request', request)
    result = OasVideo().generate(VideoGenerateRequest(model='oasis-seedance-2-0', prompt='test', images=images), make_context())
    assert result.provider_task_id == 'same-task'
    assert calls == [('POST', create_path), ('GET', create_path + '/same-task')]
