"""Offline contract tests for HiSpeed's extended Seedance task endpoint."""
import json
from unittest.mock import Mock

import httpx
import pytest

from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import failed_submission_response
from applications.hidata_backend.shared.providers import hispeed

TASKS = "https://hispeed.hidata.art/api/open/v1/contents/generations/tasks"
VIDEO = "https://hispeed.hidata.art/api/compat/wavespeed/v3/media/GT123/123?token=signed%2Fvideo"
FRAME = "https://hispeed.hidata.art/api/compat/wavespeed/v3/media/GT123/124?token=signed%2Fframe"
DONE = {"id": "GT123", "status": "succeeded", "charged_points": 283, "quoted_points": 308,
        "model": "doubao-seedance-2-5-260628", "content": {"video_url": VIDEO}}


@pytest.fixture
def route(monkeypatch):
    monkeypatch.setenv("HISPEED_API_KEY", "test-only-key")
    monkeypatch.delenv("HISPEED_ENDPOINT", raising=False)
    monkeypatch.delenv("HISPEED_SEEDANCE_25_MODEL", raising=False)
    transport = Mock()
    monkeypatch.setattr(httpx, "request", transport)
    handler, context = VideoFactory().get_model("hispeed/" + hispeed.CODE)
    return handler, context, transport


def request(**options):
    return VideoGenerateRequest(model=hispeed.CODE, prompt="小船", **options)


def test_provider_is_disabled_without_its_own_api_key(route, monkeypatch):
    handler, context, transport = route
    monkeypatch.delenv("HISPEED_API_KEY", raising=False)
    with pytest.raises(BusinessException, match="HISPEED_API_KEY"):
        handler.check_configuration()
    with pytest.raises(BusinessException):
        handler.submit_job(request(), context)
    with pytest.raises(BusinessException):
        handler.poll_job("GT123", {}, context)
    transport.assert_not_called()


def test_submit_then_poll_by_original_id_and_use_only_actual_charge(route):
    handler, context, transport = route
    assert context.provider_code == "hispeed"
    assert VideoFactory().get_model(hispeed.CODE)[0] is handler
    transport.side_effect = [
        httpx.Response(200, json={"id": "GT123", "status": "queued", "status_url": "https://ignore.invalid"}),
        httpx.Response(200, json={"id": "GT123", "status": "running"}, headers={"Retry-After": "18"}),
        httpx.Response(200, json={**DONE, "usage": {"total_tokens": 38830, "internal": "secret"},
                                  "content": {"video_url": VIDEO, "last_frame_url": FRAME}}),
    ]
    handler.check_configuration()
    submitted = handler.submit_job(request(provider_options={"_task_no": "GTlocal"}, return_last_frame=True), context)
    assert submitted.provider_task_id == "GT123" and submitted.state == "submitted"
    job = handler.poll_job("GT123", submitted.provider_state, context)
    assert job.state == "processing" and job.poll_after_seconds == 18
    done = handler.poll_job("GT123", job.provider_state, context)
    assert done.state == "completed" and done.provider_task_id == "GT123"
    assert done.result["usage"] == {"charged_points": 283, "provider_cost_cny": "2.83", "total_tokens": 38830}
    assert done.result["videos"] == [{"url": VIDEO, "last_frame_url": FRAME}]
    assert [call.args for call in transport.call_args_list] == [
        ("POST", TASKS), ("GET", TASKS + "/GT123"), ("GET", TASKS + "/GT123")]
    post, poll, _ = transport.call_args_list
    assert post.kwargs["json"] == {
        "model": "doubao-seedance-2-5-260628", "content": [{"type": "text", "text": "小船"}],
        "watermark": False, "resolution": "480p", "duration": 5, "ratio": "16:9",
        "generate_audio": False, "return_last_frame": True,
    }
    assert post.kwargs["headers"] == {"Authorization": "Bearer test-only-key", "Idempotency-Key": "hidata:GTlocal"}
    assert poll.kwargs["headers"] == {"Authorization": "Bearer test-only-key"}
    assert poll.kwargs["timeout"].read <= 15 and post.kwargs["follow_redirects"] is False
    assert post.kwargs["trust_env"] is False and poll.kwargs["trust_env"] is False


def test_internal_job_endpoint_propagates_only_safe_rejection_or_accepted_id(route, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from applications.hidata_aiend.src.controller.provider_job_controller import provider_job_router
    from applications.hidata_aiend.src.utils.exception import business_exception_handler

    _, context, transport = route
    app = FastAPI()
    app.include_router(provider_job_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "test-only")
    payload = {"family": "video", "model": context.model_ref, "action": "submit",
               "payload": {"prompt": "小船", "provider_options": {"_task_no": "GTlocal"}}}
    transport.side_effect = [
        httpx.Response(402, json={"error": {"code": "insufficient_points", "message": "secret"}}),
        httpx.Response(503, json={"error": {"message": "secret"}}),
        httpx.Response(200, json={"id": "GT123"}),
        httpx.Response(200, json=DONE),
    ]
    with TestClient(app, headers={"X-Service-Secret": "test-only"}) as client:
        path = "/internal/provider-jobs"
        assert client.post(path, json={**payload, "action": "check_config"}).status_code == 200
        transport.assert_not_called()
        rejected = client.post(path, json=payload)
        assert rejected.status_code == 422 and "secret" not in rejected.text
        assert rejected.json()["data"] == {"error_code": "PROVIDER_BALANCE_INSUFFICIENT", "submission_rejected": True}
        unknown = client.post(path, json=payload)
        assert unknown.status_code == 424 and "failover_allowed" not in unknown.text and "secret" not in unknown.text
        accepted = client.post(path, json=payload).json()["data"]
        assert accepted["provider_task_id"] == "GT123"
        finished = client.post(path, json={**payload, "payload": {}, "action": "poll",
                                           "provider_task_id": "GT123", "provider_state": accepted["provider_state"]})
        assert finished.json()["data"]["result"]["videos"][0]["url"] == VIDEO
        assert "test-only-key" not in finished.text


def test_independent_direct_submissions_have_different_keys(route, monkeypatch):
    handler, context, transport = route
    monkeypatch.setenv("HISPEED_ENDPOINT", "https://gateway.invalid/api/open/v1/")
    transport.return_value = httpx.Response(200, json={"id": "GT123"})
    for _ in range(2):
        handler.submit_job(request(), context)
    first, second = transport.call_args_list
    assert first.args[1] == "https://gateway.invalid/api/open/v1/contents/generations/tasks"
    assert first.kwargs["headers"]["Idempotency-Key"] != second.kwargs["headers"]["Idempotency-Key"]


def test_audio_only_multimodal_and_first_last_are_distinct(route):
    handler, context, _ = route
    image = "https://example.invalid/boat.jpg"
    audio = "https://example.invalid/sea.wav"
    clip = "https://example.invalid/wave.mp4"
    body = handler.build_params(request(audios=[audio], generate_audio=False), context)
    assert body["content"][-1] == {"type": "audio_url", "role": "reference_audio", "audio_url": {"url": audio}}
    assert not body["generate_audio"]
    body = handler.build_params(request(images=[{"url": image}], videos=[clip], audios=[audio],
                                        duration=30, resolution="4k", ratio="9:16", seed=0, generate_audio=True), context)
    assert [item["role"] for item in body["content"][1:]] == ["reference_image", "reference_video", "reference_audio"]
    assert body["seed"] == 0 and body["ratio"] == "9:16" and body["generate_audio"]
    frames = [{"url": image, "role": role} for role in ("first_frame", "last_frame")]
    body = handler.build_params(request(images=frames, ratio="1:1", negative_prompt="文字"), context)
    assert body["ratio"] == "adaptive" and "文字" in body["content"][0]["text"]
    assert [item["role"] for item in body["content"][1:]] == ["first_frame", "last_frame"]


@pytest.mark.parametrize("options", [
    {"provider_options": {"callback_url": "https://example.invalid"}},
    {"provider_options": {"_task_no": "bad\nheader"}},
    {"duration": 31}, {"fps": 24}, {"images": [{"url": "asset://asset-123"}]},
    {"images": [{"url": "https://example.invalid/a.jpg", "role": "first_frame"}],
     "audios": ["https://example.invalid/a.wav"]},
    {"audios": ["https://example.invalid/a.wav"] * 11},
])
def test_invalid_parameters_never_submit(route, options):
    handler, context, transport = route
    with pytest.raises(BusinessException):
        handler.submit_job(request(**options), context)
    transport.assert_not_called()


@pytest.mark.parametrize(("name", "value"), [
    ("HISPEED_API_KEY", " "), ("HISPEED_ENDPOINT", "http://gateway.invalid"),
    ("HISPEED_ENDPOINT", "https://gateway.invalid/api/v3"),
    ("HISPEED_ENDPOINT", "https://secret@gateway.invalid/api/open/v1"),
])
def test_bad_configuration_never_falls_back_to_other_credentials(route, monkeypatch, name, value):
    handler, context, transport = route
    monkeypatch.setenv(name, value)
    monkeypatch.setenv("DREAMKEY_API_KEY", "secret")
    with pytest.raises(BusinessException):
        handler.check_configuration()
    with pytest.raises(BusinessException) as raised:
        handler.submit_job(request(), context)
    assert raised.value.submission_rejected and "secret" not in str(raised.value)
    with pytest.raises(BusinessException) as raised:
        handler.poll_job("GT123", {}, context)
    assert raised.value.status_code >= 500 and not raised.value.submission_rejected
    transport.assert_not_called()


@pytest.mark.parametrize(("status", "code"), [
    (402, "PROVIDER_BALANCE_INSUFFICIENT"), (401, "VIDEO_ROUTE_UNAVAILABLE"),
    (429, "VIDEO_ROUTE_UNAVAILABLE"), (422, "GENERATION_REQUEST_REJECTED"),
])
def test_explicit_submit_rejection_is_safe_but_get_errors_keep_accepted_id(route, status, code):
    handler, context, transport = route
    transport.return_value = httpx.Response(status, json={"error": {"message": "secret", "code": "secret"}})
    with pytest.raises(BusinessException) as raised:
        handler.submit_job(request(), context)
    assert raised.value.submission_rejected and raised.value.provider_error["error_code"] == code
    assert "secret" not in str(raised.value) + json.dumps(raised.value.provider_error)
    with pytest.raises(BusinessException) as raised:
        handler.poll_job("GT123", {}, context)
    assert raised.value.status_code == 502 and not raised.value.submission_rejected


@pytest.mark.parametrize("failure", [
    httpx.ReadTimeout("secret"), httpx.WriteError("secret"), httpx.Response(500, json={"error": {"message": "secret"}}),
    httpx.Response(503, text="secret"), httpx.Response(200, json={}), httpx.Response(200, json={"id": "../bad"}),
    httpx.Response(409, json={"error": {"code": "idempotency_conflict"}}),
])
def test_lost_submission_cannot_trigger_replay_or_failover(route, failure):
    handler, context, transport = route
    transport.side_effect = [failure]
    with pytest.raises(BusinessException) as raised:
        handler.submit_job(request(), context)
    assert raised.value.status_code == 424 and raised.value.provider_error["submission_uncertain"]
    assert not failed_submission_response(raised.value) and not raised.value.submission_rejected
    assert "secret" not in str(raised.value) + json.dumps(raised.value.provider_error)
    transport.assert_called_once()


def test_checkpoint_even_on_5xx_and_reconcile_before_settlement(route):
    handler, context, transport = route
    transport.side_effect = [
        httpx.Response(503, json={"id": "GT123"}),
        httpx.Response(200, json={**DONE, "reconciliation_required": True}),
        httpx.Response(200, json=DONE),
    ]
    accepted = handler.submit_job(request(), context)
    assert accepted.state == "submitted" and accepted.provider_task_id == "GT123"
    pending = handler.poll_job("GT123", accepted.provider_state, context)
    assert pending.state == "processing" and pending.result is None
    finished = handler.poll_job("GT123", pending.provider_state, context)
    assert finished.result["usage"] == {"charged_points": 283, "provider_cost_cny": "2.83"}


@pytest.mark.parametrize("override", [
    {"id": "another", "status": "failed"}, {"model": "other"}, {"status": "new_status"},
    {"charged_points": 0}, {"charged_points": None}, {"charged_points": True}, {"charged_points": 1.5},
    {"charged_points": "3"}, {"content": {}}, {"content": {"video_url": "file:///secret"}},
    {"content": {"video_url": "https://secret@media.invalid/clip"}},
    {"content": {"video_url": VIDEO.split("?")[0]}},
    {"content": {"video_url": VIDEO.replace("GT123", "GT999")}},
    {"content": {"video_url": VIDEO, "last_frame_url": "https://secret@media.invalid/frame"}},
])
def test_malformed_or_wrong_job_and_missing_charge_keep_polling(route, override):
    handler, context, transport = route
    transport.return_value = httpx.Response(200, json={**DONE, **override})
    with pytest.raises(BusinessException) as raised:
        handler.poll_job("GT123", {}, context)
    assert raised.value.status_code == 502 and not raised.value.provider_error.get("terminal")
    assert "secret" not in str(raised.value)


@pytest.mark.parametrize("status", ["failed", "expired", "cancelled"])
def test_terminal_poll_evidence_is_task_bound_and_redacted(route, status):
    handler, context, transport = route
    transport.return_value = httpx.Response(200, json={"id": "GT123", "status": status,
        "error": {"code": "CONTENT_POLICY_VIOLATION" if status == "failed" else "secret", "message": "secret"}})
    with pytest.raises(BusinessException) as raised:
        handler.poll_job("GT123", {}, context)
    details = raised.value.provider_error
    assert raised.value.status_code == 422 and details["terminal"]
    assert details["provider_task_id"] == "GT123" and details["provider_reported_status"] == status
    assert "secret" not in str(raised.value) + json.dumps(details)
    if status == "failed":
        assert details["error_code"] == "CONTENT_POLICY_VIOLATION"
