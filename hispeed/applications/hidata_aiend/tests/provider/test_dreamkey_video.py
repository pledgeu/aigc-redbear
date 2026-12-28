from types import SimpleNamespace
from decimal import Decimal

import httpx
import pytest

from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import dreamkey as d


def adapter():
    return video_factory.get_model("dreamkey/" + d.CODE)


def test_audio_only_mov_and_native_defaults():
    handler, context = adapter()
    request = VideoGenerateRequest(model=d.CODE, prompt="音频节奏", audios=["https://example.com/a.wav"],
        duration=-1, provider_options={"output_format": "mov", "priority": 9})
    result = handler.build_params(request, context)
    assert result["duration"] == -1 and result["generate_audio"] is True
    assert result["output_format"] == "mov" and result["content"][-1]["type"] == "audio_url"


def test_adapter_does_not_require_jsonschema_in_production(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "jsonschema", None)
    handler, context = adapter()
    result = handler.build_params(VideoGenerateRequest(model=d.CODE, prompt="boat", duration=4), context)
    assert result["duration"] == 4


@pytest.mark.parametrize("provisional", [None, "task_queued"])
def test_paid_task_identity_receipt_and_resume(monkeypatch, provisional):
    handler, context = adapter()
    calls = []
    receipts = [{"data": {"task_id": "task_gateway", "status": "pending", "upstream_task_id": provisional}},
        {"data": {"task_id": "task_gateway", "id": "cgt-upstream", "status": "running",
                  **({"upstream_task_id": "cgt-upstream"} if provisional else {})}},
        {"data": {"task_id": "task_gateway", "id": "cgt-upstream", "status": "succeeded", "resolution": "480p",
            "draft": True, "duration": 4, "output_format": "mov", "usage": {"total_tokens": 10000, "completion_tokens": 9999},
            "content": {"video_url": "https://example.com/out.mov", "last_frame_url": "https://example.com/last.jpg"}}}]
    def request(method, url, **kw):
        calls.append((method, url, kw))
        return httpx.Response(200, json=receipts.pop(0))
    monkeypatch.setenv("DREAMKEY_API_KEY", "fixture")
    monkeypatch.setattr(httpx, "request", request)
    req = VideoGenerateRequest(model=d.CODE, prompt="船", resolution="480p", duration=4, return_last_frame=True,
        provider_options={"draft": True, "output_format": "mov"})
    job = handler.submit_job(req, context)
    assert job.provider_task_id == "task_gateway" and job.state == "submitted"
    job = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert job.provider_state["upstream_task_id"] == "cgt-upstream"
    job = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert job.result["provider_task_id"] == "task_gateway"
    assert job.result["usage"]["provider_cost_cny"] == "0.455"
    assert job.result["usage"]["completion_tokens"] == 9999
    assert job.result["videos"][0]["last_frame_url"].endswith("last.jpg")
    assert [x[0] for x in calls] == ["POST", "GET", "GET"]
    assert all("task_gateway" in x[1] for x in calls[1:])


@pytest.mark.parametrize("body", [
    {"status": "failed", "error": {"code": "InvalidParameter.TaskTypeConstraint", "message": "bad duration"}},
    {"status": "expired"},
])
def test_async_failure_is_terminal(monkeypatch, body):
    handler, context = adapter()
    monkeypatch.setattr(handler, "_request", lambda *_a, **_kw: {"task_id": "task_x", **body})
    with pytest.raises(BusinessException) as failed:
        handler.poll_job("task_x", {}, context)
    assert failed.value.provider_error["terminal"] is True
    assert failed.value.provider_error["provider_task_id"] == "task_x"


def test_ambiguous_post_is_never_repeated(monkeypatch):
    handler, context = adapter()
    calls = []
    def request(*args, **kwargs):
        calls.append(args)
        raise httpx.ReadTimeout("response lost")
    monkeypatch.setenv("DREAMKEY_API_KEY", "fixture")
    monkeypatch.setattr(httpx, "request", request)
    with pytest.raises(BusinessException) as failed:
        handler.submit_job(VideoGenerateRequest(model=d.CODE, prompt="船", duration=4), context)
    assert failed.value.status_code == 424
    assert failed.value.provider_error["submission_uncertain"] and len(calls) == 1


def test_draft_reuse_does_not_add_defaults_and_uses_frozen_video_rates(monkeypatch):
    handler, context = adapter()
    req = VideoGenerateRequest(model=d.CODE, prompt=d.EMPTY_PROMPT, resolution="1080p",
        provider_options={"draft_task_id": "task_gateway", "_draft_has_video": True, "_token_rates": {"1080p": "25"}})
    params = handler.build_params(req, context)
    assert params == {"model": d.MODEL_ID, "resolution": "1080p", "content": [{"type": "draft_task", "draft_task": {"id": "task_gateway"}}]}
    monkeypatch.setattr(handler, "_request", lambda *_a, **_kw: {"task_id": "task_final"})
    job = handler.submit_job(req, context)
    assert job.provider_state["rates"]["1080p"] == "25"
    assert job.provider_state["has_video"] is True


@pytest.mark.parametrize("params", [
    {"priority": 10}, {"draft": True, "resolution": "720p"},
    {"draft_task_id": "task_x", "resolution": "480p"},
    {"omni_reference_task_type": "edit", "duration": 4},
])
def test_invalid_combinations_rejected_before_submission(params):
    handler, context = adapter()
    with pytest.raises(ValueError):
        d.validate(params, [])


def test_missing_receipt_keeps_original_job(monkeypatch):
    handler, context = adapter()
    monkeypatch.setattr(handler, "_request", lambda *_: {"task_id": "task_x", "status": "succeeded", "content": {"video_url": "https://example.com/v.mp4"}})
    with pytest.raises(BusinessException) as failure:
        handler.poll_job("task_x", {"resolution": "480p"}, context)
    assert failure.value.status_code == 502 and not failure.value.provider_error.get("terminal")


@pytest.mark.parametrize("returned,state", [
    ({"task_id":"task_other"},{}),
    ({"id":"task_other"},{}),
    ({"id":"cgt-other"},{"upstream_task_id":"cgt-original"}),
    ({"id":"cgt-unbound"},{}),
    ({"task_id":"task_original","id":"cgt-other"},{"upstream_task_id":"cgt-original"}),
    ({"task_id":"task_other","id":"cgt-new","upstream_task_id":"cgt-new"},{"upstream_task_id":"task_temp"}),
    ({"task_id":"task_original","id":"cgt-new","upstream_task_id":"cgt-other"},{"upstream_task_id":"task_temp"}),
    ({"task_id":"task_original","id":"cgt-new"},{"upstream_task_id":"task_temp"}),
    ({"task_id":"task_original","upstream_task_id":"task_other"},{"upstream_task_id":"task_temp"}),
])
def test_mismatched_receipt_cannot_complete_another_job(monkeypatch,returned,state):
    handler,context=adapter()
    monkeypatch.setattr(handler,"_request",lambda *_: {**returned,"status":"running"})
    with pytest.raises(BusinessException) as failure:
        handler.poll_job("task_original",state,context)
    assert failure.value.status_code==502
