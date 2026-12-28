"""Exercise the real private job boundary with synthetic gateway replies."""
import json

import httpx
import pytest

from applications.hidata_aiend.src.controller.provider_job_controller import ProviderJobRequest, run_provider_job
from applications.hidata_aiend.src.controller.model_readiness_controller import describe, ModelReference
from applications.hidata_aiend.src.provider.osprey.seedance25 import TASKS, KEY
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import dreamkey as d


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "service")
    monkeypatch.setenv(KEY, "primary")
    monkeypatch.setenv("HISPEED_SEEDANCE_PRIMARY", "osprey")
    monkeypatch.setenv("DREAMKEY_API_KEY", "backup")
    monkeypatch.setenv("DREAMKEY_ENDPOINT", d.ENDPOINT)
    calls, replies = [], []
    def send(method, url, **kw):
        if kw.get("content") is not None:
            assert kw["headers"]["Content-Type"] == "application/json"
            kw["json"] = json.loads(kw["content"])
        calls.append((method, url, kw))
        assert kw["follow_redirects"] is False and kw["trust_env"] is False
        assert kw["headers"]["Authorization"] == ("Bearer primary" if url.startswith(TASKS) else "Bearer backup")
        response = replies.pop(0)
        if isinstance(response, Exception):
            raise response
        status, body = response
        return httpx.Response(status, json=body)
    monkeypatch.setattr(httpx, "request", send)
    return calls, replies


def step(job=None, **payload):
    request = ProviderJobRequest(family="video", model="dreamkey/" + d.CODE,
        action="poll" if job else "submit",
        payload={} if job else {"prompt": "纸船", "resolution": "480p", "duration": 4, **payload},
        provider_state=job["provider_state"] if job else {},
        provider_task_id=job["provider_task_id"] if job else "")
    return run_provider_job(request, x_service_secret="service").data


def complete(**kw):
    return {"id": "task_cn", "model": d.MODEL_ID, "status": "succeeded", "resolution": "480p",
        "duration": 4, "ratio": "1:1", "generate_audio": True, "output_format": "mp4", "draft": False,
        "usage": {"total_tokens": 38800, "completion_tokens": 38800},
        "content": {"video_url": "https://example.test/movie.mp4", "last_frame_url": "https://example.test/end.jpg"}, **kw}


def test_domestic_lifecycle_pinned_after_primary_change(transport, monkeypatch):
    calls, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, {"id": "task_cn", "status": "running"}), (200, complete())])
    job = step(ratio="1:1", return_last_frame=True, provider_options={"priority": 9, "safety_identifier": "tenant",
        "callback_url": "https://example.test/callback", "_token_rates": {"480p": "45.5"}})
    assert job["provider_state"]["seedance_channel"] == "osprey"
    params = calls[0][2]["json"]
    assert params["model"] == d.MODEL_ID and params["content"] == [{"type": "text", "text": "纸船"}]
    assert params["priority"] == 9 and params["safety_identifier"] == "tenant"
    assert not {"prompt", "callback_url", "_token_rates", "_draft_channel"}.intersection(params)
    monkeypatch.setenv("HISPEED_SEEDANCE_PRIMARY", "dreamkey")
    job = step(job)
    result = step(job)["result"]
    assert result["provider_name"] == result["provider_metadata"]["seedance_channel"] == "osprey"
    assert result["usage"]["provider_cost_cny"] == "1.7654"
    assert [(m, url) for m, url, _ in calls] == [("POST", TASKS), ("GET", TASKS+"/task_cn"), ("GET", TASKS+"/task_cn")]


@pytest.mark.parametrize("reason", [httpx.ConnectError("offline"), (429, {"error": {"code": "rate_limit"}}),
                                    (403, {"error": {"code": "insufficient_user_quota"}})])
def test_only_known_pre_acceptance_failures_use_backup(transport, reason):
    calls, replies = transport
    replies.extend([reason, (200, {"task_id": "task_dk"}), (200, {"task_id": "task_dk", "status": "running"})])
    job = step()
    assert job["provider_state"]["seedance_channel"] == "dreamkey"
    assert calls[0][2]["json"] == calls[1][2]["json"]
    assert step(job)["state"] == "processing"
    assert [u for _, u, _ in calls] == [TASKS, d.ENDPOINT+"/videos/generations", d.ENDPOINT+"/videos/tasks/task_dk"]


@pytest.mark.parametrize("reason", [httpx.ReadTimeout("lost"), (200, {}), (502, {}), (408, {}), (302, {}),
    (400, {"error": {"code": "InvalidParameter"}}), (403, {"error": {"code": "ContentRisk"}}),
    (429, {"data": {"task_id": "accepted"}}), (401, {"id": 12})])
def test_no_replay_after_ambiguous_submission_or_content_rejection(transport, reason):
    calls, replies = transport
    replies.append(reason)
    with pytest.raises(BusinessException):
        step()
    assert len(calls) == 1


@pytest.mark.parametrize("change", [{"id": "other"}, {"resolution": "720p"}, {"output_format": "mov"},
    {"draft": True}, {"model": "other"}, {"duration": 5}, {"generate_audio": False}, {"ratio": "16:9"},
    {"usage": {}}, {"content": {"video_url": "https://example.test/a.mp4"}}])
def test_detect_wrong_receipts_and_never_repost(transport, change):
    calls, replies = transport
    replies.extend([(503, {"id": "task_cn"}), (200, complete(**change))])
    job = step(ratio="1:1", return_last_frame=True)
    with pytest.raises(BusinessException) as problem:
        step(job)
    assert problem.value.status_code == 502
    assert [m for m, _, _ in calls] == ["POST", "GET"]


def test_draft_origin_and_legacy_poll(transport, monkeypatch):
    calls, replies = transport
    replies.extend([(200, {"task_id": "legacy"}), (200, {"task_id": "legacy", "status": "running"}),
                    (429, {"error": {"code": "rate_limit"}})])
    opts = {"draft_task_id": "legacy"}
    legacy = step(duration=None, resolution="1080p", provider_options=opts)
    legacy["provider_state"].pop("seedance_channel")
    assert step(legacy)["state"] == "processing"
    monkeypatch.setenv("HISPEED_SEEDANCE_PRIMARY", "dreamkey")
    with pytest.raises(BusinessException):
        step(duration=None, resolution="1080p", provider_options={"draft_task_id": "cn", "_draft_channel": "osprey"})
    assert [url for _, url, _ in calls] == [d.ENDPOINT+"/videos/generations", d.ENDPOINT+"/videos/tasks/legacy", TASKS]
    assert calls[-1][2]["json"]["content"] == [{"type": "draft_task", "draft_task": {"id": "cn"}}]


def test_separate_key_and_official_priority_limit(transport, monkeypatch):
    calls, replies = transport
    monkeypatch.delenv("DREAMKEY_API_KEY")
    ref = ModelReference(provider="dreamkey", model=d.CODE, modality="video")
    assert describe(ref) == ["text_to_video"]
    with pytest.raises(BusinessException):
        step(provider_options={"priority": 10})
    assert not calls
    monkeypatch.delenv(KEY)
    monkeypatch.setenv("OSPREY_API_KEY", "other-service")
    assert not describe(ref)


def test_terminal_failure_bound_to_id(transport):
    calls, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, {"id": "task_cn", "status": "failed", "error": {"code": "Safety"}})])
    with pytest.raises(BusinessException) as problem:
        step(step())
    assert problem.value.provider_error["terminal"] is True
    assert problem.value.provider_error["provider_task_id"] == "task_cn"
    assert len(calls) == 2


@pytest.mark.parametrize("payload", [
    {}, {"images": [{"role": "first_frame", "url": "https://example.test/start.jpg"}]},
    {"images": [{"role": "reference_image", "url": "https://example.test/photo.jpg"}]},
    {"audios": ["https://example.test/tone.wav"]},
])
def test_non_video_reference_omits_implicit_auto(transport, payload):
    calls, replies = transport
    replies.append((200, {"id": "task_cn"}))
    step(provider_options={"omni_reference_task_type": "auto"}, **payload)
    assert "omni_reference_task_type" not in calls[0][2]["json"]


@pytest.mark.parametrize("mode", ["auto", "reference", "edit", "extend"])
def test_video_modes_keep_user_intent_and_frozen_rate(transport, mode):
    calls, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(usage={"total_tokens": 77200}))])
    job = step(videos=["https://example.test/boat.mp4"], ratio="adaptive", duration=-1 if mode == "edit" else 4,
               provider_options={"omni_reference_task_type": mode, "_token_rates": {"480p": "27.3"}})
    assert calls[0][2]["json"]["omni_reference_task_type"] == mode
    assert step(job)["result"]["usage"]["provider_cost_cny"] == "2.10756"


@pytest.mark.parametrize("change", [
    {"prompt": "纸船"}, {"generate_audio": True}, {"return_last_frame": 1}, {"seed": None},
    {"duration": 5}, {"resolution": "720p"}, {"ratio": "16:9"}, {"watermark": None},
    {"priority": None}, {"safety_identifier": None}, {"execution_expires_after": None},
    {"content": [{"type": "text", "text": "纸船 --dur 4"}]}, {"tools": None},
])
def test_malformed_or_lossy_request_never_reaches_either_provider(transport, monkeypatch, change):
    calls, _ = transport
    original = d.build_params

    def broken(request, context):
        body = original(request, context)
        return {k: v for k, v in {**body, **change}.items() if v is not None}

    monkeypatch.setattr(d, "build_params", broken)
    with pytest.raises(BusinessException) as problem:
        step(ratio="1:1", seed=0, generate_audio=False, return_last_frame=True, watermark=False,
             provider_options={"priority": 0, "execution_expires_after": 3600, "safety_identifier": "tenant",
                               "web_search": True})
    assert not calls and problem.value.submission_rejected and problem.value.status_code == 422
