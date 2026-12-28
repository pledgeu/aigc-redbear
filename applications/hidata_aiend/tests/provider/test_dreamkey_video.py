import httpx
import pytest

from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_5 import HsfzSeedance25
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import dreamkey


def test_real_gateway_contract_checkpoint_poll_and_token_receipt(monkeypatch):
    monkeypatch.setenv("DREAMKEY_API_KEY", "test-key")
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    calls = []
    responses = iter([
        {"id": "task-1", "status": "queued"},
        {"id": "cgt-upstream", "task_id": "task-1", "status": "running"},
        {"id": "task-1", "status": "succeeded", "content": {"video_url": "https://example.com/video.mp4"}, "usage": {"total_tokens": 48040}},
    ])
    def transport(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return httpx.Response(200, json=next(responses))
    monkeypatch.setattr(httpx, "request", transport)
    job = handler.submit_job(VideoGenerateRequest(model=dreamkey.CODE, prompt="test", images=[{"url": "https://example.com/first.png", "role": "first_frame"}]), context)
    assert job.provider_task_id == "task-1" and job.result is None
    body = calls[0][2]["json"]
    assert calls[0][:2] == ("POST", dreamkey.ENDPOINT + "/videos/generations")
    assert calls[0][2]["headers"] == {"Authorization": "Bearer test-key"}
    assert body["model"] == dreamkey.MODEL_ID and body["resolution"] == "480p"
    assert body["content"][1]["role"] == "first_frame"
    assert body["ratio"] == "adaptive"
    assert handler.poll_job(job.provider_task_id, job.provider_state, context).state == "processing"
    done = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert done.state == "completed" and done.result["usage"]["total_tokens"] == 48040
    assert calls[-1][:2] == ("GET", dreamkey.ENDPOINT + "/videos/tasks/task-1")


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("lost"), httpx.ReadError("lost")])
def test_uncertain_paid_submit_is_never_replayed(monkeypatch, failure):
    monkeypatch.setenv("DREAMKEY_API_KEY", "test-key")
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    calls = []
    def transport(*a, **kw):
        calls.append(a)
        raise failure
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as caught:
        handler.submit_job(VideoGenerateRequest(model=dreamkey.CODE, prompt="test"), context)
    assert caught.value.status_code == 424 and caught.value.provider_error["submission_uncertain"]
    assert len(calls) == 1


def test_incomplete_receipt_keeps_original_id_and_failure_is_terminal(monkeypatch):
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    monkeypatch.setattr(handler, "_request", lambda *a, **kw: {"id": "task-1", "status": "succeeded", "content": {"video_url": "https://example.com/video.mp4"}})
    with pytest.raises(BusinessException) as caught:
        handler.poll_job("task-1", {}, context)
    assert caught.value.status_code == 502
    monkeypatch.setattr(handler, "_request", lambda *a, **kw: {"id": "task-1", "status": "failed", "error": {"code": "bad_input", "message": "invalid"}})
    with pytest.raises(BusinessException) as caught:
        handler.poll_job("task-1", {}, context)
    assert caught.value.provider_error["terminal"] is True


@pytest.mark.parametrize("values", [{"duration": 31}, {"resolution": "360p"}, {"provider_options": {"callback_url": "https://example.com"}}, {"images": [{"url": "asset://asset-123"}]}])
def test_unsupported_parameters_fail_before_spending(values):
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    with pytest.raises(BusinessException):
        handler.build_params(VideoGenerateRequest(model=dreamkey.CODE, prompt="test", **values), context)


@pytest.mark.parametrize("visuals", [
    {},
    {"images": [{"url": "https://example.invalid/scene.png", "role": "reference_image"}]},
    {"videos": ["https://example.invalid/scene.mp4"]},
])
def test_dreamkey_includes_reference_audio_even_with_output_sound_off(visuals):
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    audios = ["https://example.invalid/b.wav", "https://example.invalid/a.mp3"]
    request = VideoGenerateRequest(
        model=dreamkey.CODE, prompt="A pond", audios=audios, generate_audio=False, **visuals,
    )
    params = handler.build_params(request, context)
    assert params["generate_audio"] is False
    assert params["content"][-2:] == [
        {"type": "audio_url", "role": "reference_audio", "audio_url": {"url": url}}
        for url in audios
    ]
    assert len(params["content"]) == 3 + len(visuals)


def test_audio_only_exception_is_scoped_to_dreamkey_and_preserves_other_limits():
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    audio = "https://example.invalid/a.mp3"
    request = VideoGenerateRequest(model=dreamkey.CODE, prompt="A pond", audios=[audio])
    with pytest.raises(BusinessException, match="参考音频不能单独使用"):
        HsfzSeedance25._validate_request(request)
    for fields in [
        {"audios": [audio] * 11},
        {"images": [{"url": "https://example.invalid/scene.png", "role": "first_frame"}]},
        {"duration": 31},
    ]:
        with pytest.raises(BusinessException):
            handler.build_params(VideoGenerateRequest(**{**request.model_dump(), **fields}), context)


IMAGE_REJECTIONS = [
    ({"message": "参考图触发内容安全拦截。请更换参考图或改提示词后重试"}, "DREAMKEY_IMAGE_REJECTED"),
    ({"code": "InputImageSensitiveContentDetected"}, "DREAMKEY_IMAGE_REJECTED"),
    ({"message": "InputImageSensitiveContentDetected: https://private.invalid/input"}, "DREAMKEY_IMAGE_REJECTED"),
    ({"code": "InvalidParameter", "message": "Error while downloading image, error: expected the aspect ratio "
      "to be between 0.39 and 2.50, but received image with aspect ratio: 3.11 instead"}, "DREAMKEY_IMAGE_RATIO"),
]


@pytest.mark.parametrize("error,expected", IMAGE_REJECTIONS)
@pytest.mark.parametrize("status", [400, 422, 200])
def test_only_explicit_image_rejections_receive_safe_codes(monkeypatch, status, error, expected):
    monkeypatch.setenv("DREAMKEY_API_KEY", "test-key")
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    calls = []
    poll = status == 200
    body = {"error": error}
    if poll:
        body.update(task_id="task-1", status="failed")

    def transport(method, url, **kwargs):
        calls.append(method)
        return httpx.Response(status, json={"data": body})

    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as caught:
        if poll:
            handler.poll_job("task-1", {}, context)
        else:
            handler.submit_job(VideoGenerateRequest(model=dreamkey.CODE, prompt="test"), context)
    assert calls == (["GET"] if poll else ["POST"])
    assert caught.value.status_code == 422
    assert f"（错误码：{expected}）" in caught.value.message
    assert "private.invalid" not in caught.value.message
    evidence = caught.value.provider_error
    assert evidence["provider_error_code"] == expected
    if poll:
        assert evidence["terminal"] is True and evidence["provider_task_id"] == "task-1"
    else:
        assert evidence["submission_uncertain"] is False and evidence["submission_has_task_id"] is False


@pytest.mark.parametrize("status,error,expected_status,expected_message", [
    (400, {}, 422, "DreamKey 请求失败（HTTP 400）"),
    (400, {"code": "InvalidParameter", "message": "invalid image"}, 422, "DreamKey 请求失败（HTTP 400）"),
    (422, {"message": "output video aspect ratio out of range"}, 422, "DreamKey 请求失败（HTTP 422）"),
    (400, {"code": "InputVideoSensitiveContentDetected"}, 422, "DreamKey 请求失败（HTTP 400）"),
    (400, {"message": "insufficient credits"}, 422, "DreamKey 供应商余额不足（错误码：PROVIDER_BALANCE_INSUFFICIENT）"),
    (408, IMAGE_REJECTIONS[0][0], 424, "DreamKey 请求失败（HTTP 408）"),
    (500, IMAGE_REJECTIONS[0][0], 424, "DreamKey 请求失败（HTTP 500）"),
])
def test_generic_balance_and_ambiguous_submissions_keep_their_contract(
    monkeypatch, status, error, expected_status, expected_message,
):
    monkeypatch.setenv("DREAMKEY_API_KEY", "test-key")
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: httpx.Response(status, json={"error": error}))
    with pytest.raises(BusinessException) as caught:
        handler.submit_job(VideoGenerateRequest(model=dreamkey.CODE, prompt="test"), context)
    assert caught.value.status_code == expected_status
    assert caught.value.message == expected_message
    evidence = caught.value.provider_error
    assert evidence["submission_uncertain"] is (expected_status == 424)
    assert evidence["provider_error_code"] == (
        "PROVIDER_BALANCE_INSUFFICIENT" if "余额不足" in expected_message else error.get("code", "")
    )


def test_accepted_id_and_nonterminal_polls_override_rejection_text(monkeypatch):
    monkeypatch.setenv("DREAMKEY_API_KEY", "test-key")
    handler, context = VideoFactory().get_model(dreamkey.CODE)
    replies = iter([(400, "task-1", "failed"), (400, "task-1", "failed"),
                    (200, "task-2", "failed"), (200, "task-1", "processing"), (200, "task-1", "expired")])

    def transport(*args, **kwargs):
        status, task_id, state = next(replies)
        return httpx.Response(status, json={"task_id": task_id, "status": state, "error": IMAGE_REJECTIONS[0][0]})

    monkeypatch.setattr(httpx, "request", transport)
    job = handler.submit_job(VideoGenerateRequest(model=dreamkey.CODE, prompt="test"), context)
    assert job.provider_task_id == "task-1"
    for _ in range(2):
        with pytest.raises(BusinessException) as caught:
            handler.poll_job(job.provider_task_id, job.provider_state, context)
        assert caught.value.status_code == 502 and "DREAMKEY_IMAGE" not in caught.value.message
    assert handler.poll_job(job.provider_task_id, job.provider_state, context).state == "processing"
    with pytest.raises(BusinessException) as caught:
        handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert caught.value.provider_error["provider_reported_status"] == "expired"
    assert "DREAMKEY_IMAGE" not in caught.value.message
