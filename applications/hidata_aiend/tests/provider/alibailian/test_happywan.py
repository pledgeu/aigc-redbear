from copy import deepcopy
from dataclasses import replace

import pytest

from applications.hidata_backend.shared.providers import happywan
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_happywan import AlblHappyWan
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_video import AlblVideo, albl_client
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException

CONTEXT = ProviderContext(provider_code="alibailian", model_code=happywan.MODEL_CODE, model_id="happywan")
URL = "https://example.com/media.mp4"


@pytest.mark.parametrize("code", list(happywan.MODELS))
@pytest.mark.parametrize("resolution", ["480p", "720p", "1080p"])
@pytest.mark.parametrize("ratio", ["16:9", "21:9"])
@pytest.mark.parametrize("duration", [5, 6, 15, 30, 45])
def test_native_request_preserves_existing_product_parameters(code, resolution, ratio, duration):
    request = VideoGenerateRequest(model=happywan.MODEL_CODE, prompt="Test", resolution=resolution, ratio=ratio, duration=duration,
        images=[{"url": URL}], videos=[URL], audios=[URL], provider_options={"videos_durations": [3], "audios_durations": [2]})
    body = AlblVideo.HTTP_BUILDERS[code].build_params(request, replace(CONTEXT, model_code=code, model_id=happywan.MODELS[code]["model_id"]))
    assert body["model"] == happywan.MODELS[code]["model_id"]
    assert body["parameters"] == {"resolution": resolution.upper(), "ratio": ratio, "duration": duration,
                                   "audio": True, "reference_task_type": "reference"}
    assert [m["type"] for m in body["input"]["media"]] == ["reference_image", "reference_video", "reference_audio"]
    assert "lane_ids" not in str(body) and "videos_durations" not in str(body)


@pytest.mark.parametrize("params", [{"duration": 4}, {"ratio": "9:16"}, {"fps": 30}, {"negative_prompt": "bad"},
    {"images": [{"url": URL, "role": "first_frame"}]}, {"videos": [URL]},
    {"videos": [URL], "provider_options": {"videos_durations": [46]}},
    {"provider_options": {"reference_task_type": "edit"}}])
def test_invalid_or_different_product_parameters_are_rejected(params):
    with pytest.raises(BusinessException):
        AlblHappyWan.build_params(VideoGenerateRequest(model=happywan.MODEL_CODE, prompt="Test", **params), CONTEXT)


def test_standard_model_cannot_silently_become_prime():
    with pytest.raises(BusinessException):
        AlblHappyWan.build_params(VideoGenerateRequest(model=happywan.MODEL_CODE, prompt="Test"), replace(CONTEXT, model_id="happywan-prime"))


def test_restart_polls_same_id_and_keeps_provider_duration_receipt(monkeypatch):
    calls = []
    usage = {"duration": 8.04, "input_video_duration": 3, "output_video_duration": 5.04}
    def transport(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"output": {"task_id": "paid-1", "task_status": "PENDING" if method == "POST" else "SUCCEEDED",
                            "video_url": "https://example.com/output.mp4"}, "usage": deepcopy(usage)}
    monkeypatch.setattr(albl_client, "request", transport)
    submitted = AlblVideo().submit_job(VideoGenerateRequest(model=happywan.MODEL_CODE, prompt="Test", duration=5), CONTEXT)
    assert calls[0][2]["headers"]["X-DashScope-Async"] == "enable"
    completed = AlblVideo().poll_job(submitted.provider_task_id, submitted.provider_state, CONTEXT)
    assert [c[0] for c in calls] == ["POST", "GET"]
    assert calls[1][1] == "/tasks/paid-1"
    assert completed.result["usage"] == usage
    assert completed.result["videos"][0]["duration"] == 5.04
