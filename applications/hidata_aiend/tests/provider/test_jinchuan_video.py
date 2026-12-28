import httpx
import pytest

from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.jinchuan.jinchuan_video import JinchuanVideo
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def isolated_provider_environment(monkeypatch):
    monkeypatch.setenv("JINCHUAN_API_KEY", "test-key")
    monkeypatch.setenv("JINCHUAN_ENDPOINT", "https://provider.invalid/api/v1")


def request(**kwargs):
    return VideoGenerateRequest(model="jinchuan-seedance-2-5", prompt="产品展示", **kwargs)


def context():
    return VideoFactory().get_model("jinchuan-seedance-2-5")[1]


def test_submit_and_poll_use_documented_protocol_and_preserve_duration(monkeypatch):
    monkeypatch.setenv("JINCHUAN_ENDPOINT", "https://ai.jinchuan.xin/api/v1")
    monkeypatch.setenv("JINCHUAN_API_KEY", "test-key")
    calls = []
    responses = iter([
        {"task_id": 18, "status": "processing", "result_url": ""},
        {"task_id": 18, "status": "processing", "result_url": ""},
        {"task_id": 18, "status": "succeeded", "result_url": "https://example.com/video.mp4"},
    ])

    def transport(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return httpx.Response(200, json=next(responses))

    monkeypatch.setattr(httpx, "request", transport)
    adapter = JinchuanVideo()
    job = adapter.submit_job(request(duration=12, generate_audio=False, images=[{"url": "https://example.com/ref.jpg"}]), context())
    for _ in range(2):
        job = adapter.poll_job(job.provider_task_id, job.provider_state, context())
    assert [call[0] for call in calls] == ["POST", "GET", "GET"]
    assert calls[0][1] == "https://ai.jinchuan.xin/api/v1/video-tasks"
    assert calls[1][1].endswith("/video-tasks/18")
    assert calls[0][2]["headers"] == {"X-API-Key": "test-key"}
    assert calls[0][2]["json"]["model_code"] == "Sd-2.5"
    assert calls[0][2]["json"]["resolution"] == "720P"
    assert calls[0][2]["json"]["video_mode"] == "reference"
    assert calls[0][2]["json"]["reference_image_urls"] == ["https://example.com/ref.jpg"]
    assert calls[0][2]["json"]["video_urls"] == []
    assert calls[0][2]["json"]["with_audio"] is False
    assert job.state == "completed"
    assert job.result["usage"] == {"requested_video_duration": 12}


def test_frames_are_ordered_and_invalid_combinations_rejected():
    frames = [{"url": "https://example.com/last.png", "role": "last_frame"},
              {"url": "https://example.com/first.png", "role": "first_frame"}]
    params = JinchuanVideo.build_params(request(images=frames), context())
    assert params["video_mode"] == "frames"
    assert params["reference_image_urls"] == [frames[1]["url"], frames[0]["url"]]
    for invalid in [
        {"images": frames, "audios": ["https://example.com/ref.mp3"]},
        {"images": frames[:1]}, {"resolution": "4k"}, {"duration": 31},
        {"images": [{"url": "asset://asset-123"}]},
        {"provider_options": {"web_search": True}},
    ]:
        with pytest.raises(BusinessException):
            JinchuanVideo.build_params(request(**invalid), context())


def test_failure_is_terminal_and_invalid_result_does_not_poll_forever(monkeypatch):
    adapter = JinchuanVideo()
    for status, extra in [("failed", {"error_message": "余额不足"}), ("canceled", {}), ("succeeded", {"result_url": ""})]:
        monkeypatch.setattr(adapter, "_request", lambda *a, **k: {"task_id": 18, "status": status, **extra})
        with pytest.raises(BusinessException) as error:
            adapter.poll_job("18", {"requested_duration": 5}, context())
        assert error.value.provider_error["terminal"] is True
        assert error.value.status_code == 422
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: {"task_id": 19, "status": "processing"})
    with pytest.raises(BusinessException, match="ID 不匹配"):
        adapter.poll_job("18", {}, context())


def test_missing_key_and_uncertain_submission_never_retry(monkeypatch):
    monkeypatch.setenv("JINCHUAN_API_KEY", "")
    with pytest.raises(BusinessException, match="JINCHUAN_API_KEY"):
        JinchuanVideo().submit_job(request(), context())
    monkeypatch.setenv("JINCHUAN_API_KEY", "test-key")
    monkeypatch.setenv("JINCHUAN_ENDPOINT", "https://ai.jinchuan.xin/api/v1")
    calls = []

    def timeout(*args, **kwargs):
        calls.append(args)
        raise httpx.ReadTimeout("uncertain")

    monkeypatch.setattr(httpx, "request", timeout)
    with pytest.raises(BusinessException) as error:
        JinchuanVideo().submit_job(request(), context())
    assert error.value.status_code == 424
    assert error.value.provider_error["transport_error_type"] == "ReadTimeout"
    assert error.value.provider_error["submission_uncertain"] is True
    assert len(calls) == 1


def test_sd25_reference_videos_are_forwarded():
    params = JinchuanVideo.build_params(request(videos=["https://example.com/ref.mp4"]), context())
    assert params["video_urls"] == ["https://example.com/ref.mp4"]


def test_sd25_live_catalog_enforces_15000_character_prompt_limit(monkeypatch):
    # The same catalog publishes supported_params.prompt_max_length=15000.
    calls = []
    def transport(*args, **kwargs):
        calls.append((args, kwargs))
        return httpx.Response(422, json={"detail": "当前模型不支持视频素材或提示词长度超限"})
    monkeypatch.setattr(httpx, "request", transport)
    over_limit = VideoGenerateRequest(model="jinchuan-seedance-2-5", prompt="测" * 15001)
    with pytest.raises(BusinessException, match="长度限制"):
        JinchuanVideo().submit_job(over_limit, context())
    assert calls == []
    at_limit = VideoGenerateRequest(model="jinchuan-seedance-2-5", prompt="测" * 15000)
    assert len(JinchuanVideo.build_params(at_limit, context())["prompt"]) == 15000


@pytest.mark.parametrize("status,content_type", [(504, "text/html"), (502, "text/plain"), (500, "text/plain"), (200, "text/html")])
def test_non_json_submission_preserves_safe_uncertainty_diagnostics(monkeypatch, status, content_type):
    monkeypatch.setenv("JINCHUAN_API_KEY", "test-key")
    monkeypatch.setenv("JINCHUAN_ENDPOINT", "https://ai.jinchuan.xin/api/v1")
    calls = []
    def transport(*args, **kwargs):
        calls.append(args)
        return httpx.Response(status, text="<html>private-url?token=private-value</html>",
                              headers={"content-type": content_type + "; charset=utf-8"})
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as error:
        JinchuanVideo().submit_job(request(images=[{"url": "https://example.com/ref.jpg"}]), context())
    assert error.value.status_code == 424
    assert "提交结果不确定" in str(error.value)
    assert f"HTTP {status}" in str(error.value)
    assert error.value.provider_error["upstream_http_status"] == status
    assert error.value.provider_error["response_content_type"] == content_type
    assert error.value.provider_error["submission_uncertain"] is True
    assert not error.value.submission_rejected
    assert "private-value" not in str(error.value.provider_error) + str(error.value)
    assert len(calls) == 1


def test_non_json_poll_failure_does_not_claim_uncertain_submission(monkeypatch):
    monkeypatch.setenv("JINCHUAN_API_KEY", "test-key")
    monkeypatch.setenv("JINCHUAN_ENDPOINT", "https://ai.jinchuan.xin/api/v1")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(504, text="gateway timeout"))
    with pytest.raises(BusinessException) as error:
        JinchuanVideo().poll_job("known-task", {"requested_duration": 5}, context())
    assert error.value.status_code == 502
    assert "查询暂时失败" in str(error.value)
    assert error.value.provider_error["upstream_http_status"] == 504
    assert not error.value.provider_error.get("submission_uncertain")


@pytest.mark.parametrize("status", [408, 500, 502, 503, 504])
def test_json_gateway_failure_is_also_uncertain_and_never_retried(monkeypatch, status):
    calls = []
    def transport(*args, **kwargs):
        calls.append(args)
        return httpx.Response(status, json={"detail": "gateway timeout"})
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as error:
        JinchuanVideo().submit_job(request(), context())
    assert error.value.status_code == 424
    assert error.value.provider_error["upstream_http_status"] == status
    assert error.value.provider_error["submission_uncertain"] is True
    assert len(calls) == 1


def test_json_rejection_retains_provider_reason_and_http_diagnostics(monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(
        422, json={"code": "INVALID_INPUT", "detail": "参考音频时长超过限制"}))
    with pytest.raises(BusinessException, match="参考音频时长超过限制") as error:
        JinchuanVideo().submit_job(request(), context())
    assert error.value.status_code == 422
    assert error.value.provider_error["provider_error_code"] == "INVALID_INPUT"
    assert error.value.provider_error["upstream_http_status"] == 422
    assert not error.value.provider_error.get("submission_uncertain")


def test_missing_task_id_is_uncertain_and_never_resubmitted(monkeypatch):
    calls = []
    def transport(*args, **kwargs):
        calls.append(args)
        return httpx.Response(200, json={"status": "processing"})
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException, match="提交结果不确定") as error:
        JinchuanVideo().submit_job(request(), context())
    assert error.value.status_code == 424
    assert error.value.provider_error["submission_uncertain"] is True
    assert error.value.provider_error["provider_error_code"] == "MISSING_PROVIDER_TASK_ID"
    assert not error.value.submission_rejected
    assert len(calls) == 1


def test_non_json_rejection_does_not_repeat_submission(monkeypatch):
    calls = []
    def transport(*args, **kwargs):
        calls.append(args)
        return httpx.Response(422, text="upstream error page")
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as error:
        JinchuanVideo().submit_job(request(), context())
    assert error.value.provider_error["upstream_http_status"] == 422
    assert error.value.provider_error["submission_uncertain"] is True
    assert not error.value.submission_rejected
    assert len(calls) == 1


def test_sd25_capability_change_keeps_existing_paid_task_pollable(monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, json={
        "task_id": "previous-video-task", "status": "succeeded", "result_url": "https://example.com/result.mp4"}))
    job = JinchuanVideo().poll_job("previous-video-task", {"requested_duration": 20}, context())
    assert job.provider_task_id == "previous-video-task"
    assert job.state == "completed"
    assert job.result["usage"] == {"requested_video_duration": 20}


def test_supported_fullcup_model_still_forwards_video_reference():
    video = "https://example.com/ref.mp4"
    model = "jinchuan-seedance-2-0-mini"
    params = JinchuanVideo.build_params(VideoGenerateRequest(model=model, prompt="镜头轻推", videos=[video]),
                                       VideoFactory().get_model(model)[1])
    assert params["video_urls"] == [video]
    assert params["video_mode"] == "reference"


def test_garbled_gateway_500_is_not_permission_to_submit_a_second_job(monkeypatch):
    from applications.hidata_aiend.src.utils.provider_availability import failed_submission_response
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: httpx.Response(500, text="gateway error"))
    with pytest.raises(BusinessException) as raised:
        JinchuanVideo().submit_job(request(), context())
    assert raised.value.provider_error["submission_uncertain"] is True
    assert not failed_submission_response(raised.value)
