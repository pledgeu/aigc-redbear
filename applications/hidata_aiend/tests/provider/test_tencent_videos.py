from unittest.mock import Mock

import pytest

from applications.hidata_aiend.src.provider.tencent_tokenhub import (
    tencent_video as module,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def context(code):
    return ProviderContext(
        provider_code="tencent_tokenhub", model_code=code, model_id="configured"
    )


@pytest.mark.parametrize(
    "code", ["tencent-minimax-h3", "tencent-minimax-h3-max", "hy-video-1-5"]
)
def test_submit_then_poll_without_repeat_post(monkeypatch, code):
    monkeypatch.setenv("TENCENT_TOKENHUB_API_KEY", "test-only")
    task = {
        "id": "task-1",
        "status": "succeeded",
        "duration": 5,
        "content": {"url": "https://example.com/clip.mp4"},
    }
    completed = (
        {"task": task}
        if code != "hy-video-1-5"
        else {"task_id": "task-1", "status": "succeeded", "videos": [task["content"]]}
    )
    http = Mock(
        side_effect=[
            Mock(status_code=200, headers={}, json=lambda: {"task_id": "task-1"}),
            Mock(status_code=200, headers={}, json=lambda: completed),
        ]
    )
    monkeypatch.setattr(module.requests, "request", http)
    handler = module.TencentVideo()
    job = handler.submit_job(
        VideoGenerateRequest(model=code, prompt="waves", duration=5), context(code)
    )
    result = handler.poll_job(job.provider_task_id, job.provider_state, context(code))
    assert result.state == "completed" and result.result["videos"][0]["url"].endswith(
        "clip.mp4"
    )
    assert [call.args[0] for call in http.call_args_list] == ["POST", "GET"]
    assert http.call_args_list[1].args[1].endswith("/tasks/task-1")


def test_poll_failure_must_match_known_task_and_be_explicit(monkeypatch):
    handler = module.TencentVideo()
    monkeypatch.setattr(
        handler,
        "_request",
        lambda *a, **k: {"task_id": "different", "status": "failed"},
    )
    with pytest.raises(BusinessException) as error:
        handler.poll_job("original", {}, context("hy-video-1-5"))
    assert error.value.status_code != 422
    monkeypatch.setattr(
        handler,
        "_request",
        lambda *a, **k: {
            "task_id": "original",
            "status": "failed",
            "error": {"code": "1300"},
        },
    )
    with pytest.raises(BusinessException) as error:
        handler.poll_job("original", {}, context("hy-video-1-5"))
    assert error.value.status_code == 422


def test_max_and_hy_reject_unsupported_parameters_before_paid_request():
    with pytest.raises(BusinessException):
        module.TencentVideo.build_payload(
            VideoGenerateRequest(
                model="tencent-minimax-h3-max", prompt="x", resolution="2k"
            ),
            context("tencent-minimax-h3-max"),
        )
    with pytest.raises(BusinessException):
        module.TencentVideo.build_payload(
            VideoGenerateRequest(model="hy-video-1-5", prompt="x", duration=10),
            context("hy-video-1-5"),
        )
