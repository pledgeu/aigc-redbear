from types import SimpleNamespace

import pytest

from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_video import (
    AlblVideo,
    albl_client,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def context(code="wan3-0-video"):
    return ProviderContext(
        provider_code="alibailian", model_code=code, model_id="configured-model"
    )


def test_native_submit_and_restarted_poll_never_resubmit(monkeypatch):
    calls = []

    def transport(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {
            "output": {
                "task_id": "job-1",
                "task_status": "RUNNING" if method == "POST" else "SUCCEEDED",
                "video_url": "https://example.com/result.mp4",
            }
        }

    monkeypatch.setattr(albl_client, "request", transport)
    request = VideoGenerateRequest(
        model="alibailian/wan3-0-video", prompt="商品演示", duration=5
    )
    job = AlblVideo().submit_job(request, context())
    assert job.state == "submitted" and job.result is None
    assert job.provider_task_id == "job-1"
    assert calls[0][2]["json"]["parameters"]["duration"] == 5
    finished = AlblVideo().poll_job(job.provider_task_id, job.provider_state, context())
    assert finished.state == "completed"
    assert finished.result["videos"][0]["url"] == "https://example.com/result.mp4"
    assert [c[0] for c in calls] == ["POST", "GET"]


def test_sdk_submit_does_not_wait_or_lose_id(monkeypatch):
    handler = AlblVideo()
    calls = []

    def call(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=200, output={"task_id": "sdk-id"})

    handler.client = SimpleNamespace(VideoSynthesis=SimpleNamespace(call=call))
    job = handler.submit_job(
        VideoGenerateRequest(model="alibailian/happyhorse-1-0-t2v", prompt="商品演示"),
        context("happyhorse-1-0-t2v"),
    )
    assert job.provider_task_id == "sdk-id"
    assert len(calls) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"output": {"task_id": "different", "task_status": "SUCCEEDED"}},
        {"output": {"task_id": "job", "task_status": "SUCCEEDED"}},
        {"output": {"task_id": "job", "task_status": "NEW_UNDOCUMENTED"}},
    ],
)
def test_protocol_or_output_errors_do_not_fake_terminal_failure(monkeypatch, payload):
    monkeypatch.setattr(albl_client, "request", lambda *a, **k: payload)
    with pytest.raises(BusinessException) as error:
        AlblVideo().poll_job("job", {}, context())
    assert error.value.status_code == 502


def test_explicit_provider_failure_is_terminal(monkeypatch):
    monkeypatch.setattr(
        albl_client,
        "request",
        lambda *a, **k: {"output": {"task_id": "job", "task_status": "FAILED"}},
    )
    with pytest.raises(BusinessException) as error:
        AlblVideo().poll_job("job", {}, context())
    assert error.value.status_code == 422
