from types import SimpleNamespace

import httpx
import pytest

from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.jinchuan.jinchuan_video import JinchuanVideo
from applications.hidata_aiend.src.provider.jinchuan.models import MODELS
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException

IMAGE = {"url": "https://example.com/tea.jpg"}
NEW_MODELS = {
    "jinchuan-seedance-2-0": "Sd-2.0", "jinchuan-seedance-2-0-fast": "Sd-2.0fast",
    "jinchuan-seedance-2-0-mini": "Sd2.0 mini", "jinchuan-wan-3-0": "37",
    "jinchuan-kling-4": "43", "jinchuan-minimax-h3": "49",
}


@pytest.mark.parametrize("code,upstream", NEW_MODELS.items())
def test_routes_submit_poll_and_resume_requested_duration(monkeypatch, code, upstream):
    adapter, context = VideoFactory().get_model(code)
    monkeypatch.setenv("JINCHUAN_ENDPOINT", "https://ai.jinchuan.xin/api/v1")
    monkeypatch.setenv("JINCHUAN_API_KEY", "test")
    calls = []
    def transport(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return httpx.Response(200, json={"task_id": "tsk_abc", "status": "processing"} if method == "POST" else
                              {"task_id": "tsk_abc", "status": "succeeded", "result_url": "https://example.com/output.mp4"})
    monkeypatch.setattr(httpx, "request", transport)
    job = adapter.submit_job(VideoGenerateRequest(model=code, prompt="Tea on a wooden table", duration=5, images=[IMAGE]), context)
    assert job.provider_task_id == "tsk_abc"
    assert calls[0][2]["json"]["model_code"] == upstream
    assert calls[0][2]["json"]["video_mode"] == "reference"
    job = JinchuanVideo().poll_job(job.provider_task_id, job.provider_state, context)
    assert job.result["usage"] == {"requested_video_duration": 5}
    assert calls[1][1].endswith("/video-tasks/tsk_abc")


@pytest.mark.parametrize("code,params", [
    ("jinchuan-seedance-2-0", {"videos": ["https://example.com/ref.mp4"] * 4}),
    ("jinchuan-minimax-h3", {"videos": ["https://example.com/ref.mp4"]}),
    ("jinchuan-minimax-h3", {"resolution": "2k"}),
    ("jinchuan-wan-3-0", {"duration": 6}),
    ("jinchuan-seedance-2-0-fast", {"images": []}),
    ("jinchuan-seedance-2-0-mini", {"images": []}),
    ("jinchuan-seedance-2-0-fast", {"images": [{**IMAGE, "role": "first_frame"}]}),
    ("jinchuan-kling-4", {"images": [IMAGE] * 11}),
    ("jinchuan-seedance-2-0-mini", {"videos": ["https://example.com/ref.mp4"] * 4}),
])
def test_rejects_unsupported_inputs_before_paid_submission(code, params):
    context = VideoFactory().get_model(code)[1]
    request = VideoGenerateRequest(**{"model": code, "prompt": "Tea", "images": [IMAGE], **params})
    with pytest.raises(BusinessException):
        JinchuanVideo.build_params(request, context)


def test_upstream_resolution_case_and_frames():
    for code, resolution, expected in [("jinchuan-seedance-2-0", "4k", "4K"),
                                       ("jinchuan-kling-4", "1080p", "1080p"),
                                       ("jinchuan-minimax-h3", "768p", "768p")]:
        request = VideoGenerateRequest(model=code, prompt="Tea", resolution=resolution, images=[IMAGE])
        assert JinchuanVideo.build_params(request, VideoFactory().get_model(code)[1])["resolution"] == expected
    code = "jinchuan-kling-4"
    request = VideoGenerateRequest(model=code, prompt="Tea", images=[{**IMAGE, "role": "first_frame"}])
    assert JinchuanVideo.build_params(request, VideoFactory().get_model(code)[1])["video_mode"] == "frames"


def test_unknown_models_fail_closed():
    with pytest.raises(BusinessException):
        JinchuanVideo.build_params(VideoGenerateRequest(model="unknown", prompt="Tea"), SimpleNamespace(model_code="unknown"))
