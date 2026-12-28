import httpx
import pytest

from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import XiaojuziFullVideo, XiaojuziVideo
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("XIAOJUZI_API_KEY", "test-key")
    monkeypatch.setenv("XIAOJUZI_ENDPOINT", "https://api.xjzapi.cc/v1")
    monkeypatch.delenv("XIAOJUZI_SEEDANCE_2_5_C3_MODEL", raising=False)


def context():
    return VideoFactory().get_model("xiaojuzi/xiaojuzi-seedance-2-5-c3")[1]


def full_context():
    return ProviderContext(provider_code="xiaojuzi", model_code=XiaojuziFullVideo.MODEL_CODE,
                           model_id=XiaojuziFullVideo.MODEL_ID)


def test_provider_adapters_keep_distinct_billing_modes():
    assert XiaojuziVideo.BILLING_MODE == "per_call"
    assert XiaojuziFullVideo.BILLING_MODE == "per_second"


def request(**kwargs):
    return VideoGenerateRequest(model=XiaojuziVideo.MODEL_CODE, prompt="产品展示", **kwargs)


def test_documented_c3_protocol_and_durable_id(monkeypatch):
    calls = []
    responses = iter([
        {"task_id": "paid/18", "status": "completed", "metadata": {"url": "malformed"}},
        {"id": "paid/18", "status": "in_progress"},
        {"task_id": "paid/18", "status": "completed", "metadata": {"url": "https://example.com/out.mp4"},
         "result_urls": ["https://example.com/wrong.mp4"]},
    ])

    def transport(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return httpx.Response(200, json=next(responses))

    monkeypatch.setattr(httpx, "request", transport)
    adapter = XiaojuziVideo()
    job = adapter.submit_job(request(duration=30, resolution="720p", ratio="9:16",
                                     images=[{"url": "https://example.com/image.jpg"}],
                                     audios=["https://example.com/audio.mp3"]), context())
    assert job.state == "submitted" and job.provider_task_id == "paid/18"
    assert calls[0][2]["json"] == {"model": "vip-seedance-2.5-c3", "prompt": "产品展示", "duration": 30,
                                     "resolution": "720p", "ratio": "9:16",
                                     "images": ["https://example.com/image.jpg"], "audios": ["https://example.com/audio.mp3"]}
    assert calls[0][2]["headers"] == {"Authorization": "Bearer test-key", "X-Xiaojuzi-Media-Contract": "1"}
    assert calls[0][2]["timeout"].read < 75
    assert calls[0][2]["follow_redirects"] is False
    job = adapter.poll_job(job.provider_task_id, job.provider_state, context())
    assert job.state == "processing"
    job = adapter.poll_job(job.provider_task_id, job.provider_state, context())
    assert [c[0] for c in calls] == ["POST", "GET", "GET"]
    assert calls[0][1] == "https://api.xjzapi.cc/v1/videos"
    assert calls[1][1].endswith("/videos/paid%2F18")
    assert job.result["videos"] == [{"url": "https://example.com/out.mp4"}]
    assert job.result["usage"] == {"output_count": 1}


@pytest.mark.parametrize("params", [
    {"videos": ["https://example.com/ref.mp4"]}, {"duration": 4}, {"duration": 31},
    {"resolution": "1080p"}, {"ratio": "adaptive"}, {"generate_audio": False},
    {"images": [{"url": "https://example.com/ref.jpg", "role": "first_frame"}]},
    {"images": [{"url": "asset://asset-123"}]},
    {"images": [{"url": "https://example.com/ref.jpg"}] * 31},
    {"audios": ["https://example.com/a.mp3"] * 11}, {"provider_options": {"model": "other"}},
    {"watermark": False}, {"return_last_frame": False}, {"seed": 1}, {"fps": 24},
])
def test_unsupported_requests_fail_before_paid_post(monkeypatch, params):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("No paid submission allowed"))
    with pytest.raises(BusinessException):
        XiaojuziVideo().submit_job(request(**params), context())


def test_limits_and_no_accidental_per_second_override(monkeypatch):
    params = XiaojuziVideo.build_params(request(duration=5, images=[{"url": "https://example.com/r.jpg"}] * 30,
                                                audios=["https://example.com/a.mp3"] * 10), context())
    assert len(params["images"]) == 30 and len(params["audios"]) == 10
    monkeypatch.setenv("XIAOJUZI_SEEDANCE_2_5_C3_MODEL", "vip-seedance-2.5-C2")
    with pytest.raises(BusinessException, match="仅支持"):
        XiaojuziVideo.build_params(request(), context())
    monkeypatch.delenv("XIAOJUZI_SEEDANCE_2_5_C3_MODEL")
    with pytest.raises(BusinessException, match="5000"):
        XiaojuziVideo.build_params(request().model_copy(update={"prompt": "字" * 5001}), context())


@pytest.mark.parametrize("response", [httpx.Response(502, text="private-key"), httpx.Response(200, json=[]),
                                       httpx.Response(200, json={}), httpx.Response(200, json={"id": True})])
def test_uncertain_submit_never_retries_or_leaks_body(monkeypatch, response):
    calls = []
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: calls.append(a) or response)
    with pytest.raises(BusinessException) as error:
        XiaojuziVideo().submit_job(request(), context())
    assert error.value.status_code == 424
    assert error.value.provider_error["submission_uncertain"] is True
    assert "private-key" not in str(error.value)
    assert len(calls) == 1


def test_network_failure_and_missing_key(monkeypatch):
    def timeout(*a, **kw):
        raise httpx.ReadTimeout("private transport URL")
    monkeypatch.setattr(httpx, "request", timeout)
    with pytest.raises(BusinessException) as error:
        XiaojuziVideo().submit_job(request(), context())
    assert error.value.status_code == 424 and "private" not in str(error.value)
    monkeypatch.setenv("XIAOJUZI_API_KEY", "")
    with pytest.raises(BusinessException, match="XIAOJUZI_API_KEY"):
        XiaojuziVideo().submit_job(request(), context())


@pytest.mark.parametrize("task", [
    {"status": "failed", "error": {"code": "FAILED", "message": "failure"}},
    {"status": "completed", "metadata": {}},
    {"status": "completed", "metadata": {"url": "file:///private"}},
    {"status": "completed", "result_urls": ["https://example.com/not-contract.mp4"]},
])
def test_failure_or_invalid_output_is_terminal(monkeypatch, task):
    adapter = XiaojuziVideo()
    monkeypatch.setattr(adapter, "_request", lambda *a, **kw: {"id": "paid", **task})
    with pytest.raises(BusinessException) as error:
        adapter.poll_job("paid", {}, context())
    assert error.value.provider_error["terminal"] is True


def test_poll_id_and_status_validation(monkeypatch):
    adapter = XiaojuziVideo()
    for payload in [{"id": "other", "status": "completed"}, {"id": "paid", "status": "unknown"}]:
        monkeypatch.setattr(adapter, "_request", lambda *a, **kw: payload)
        with pytest.raises(BusinessException) as error:
            adapter.poll_job("paid", {}, context())
        assert error.value.status_code == 502
    monkeypatch.setattr(adapter, "_request", lambda *a, **kw: {"id": "paid", "status": "queued"})
    assert adapter.poll_job("paid", {}, context()).state == "submitted"


def test_authenticated_content_is_transferred_without_exposing_key(monkeypatch):
    import base64
    from contextlib import contextmanager
    payload = b'\x00\x00\x00\x18ftypmp42' + b'video-data'
    calls = []
    @contextmanager
    def stream(method, url, **kwargs):
        calls.append((method, url, kwargs))
        yield httpx.Response(200, content=payload, headers={'Content-Type': 'video/mp4', 'Content-Length': str(len(payload))})
    monkeypatch.setattr(httpx, 'stream', stream)
    monkeypatch.setattr(httpx, 'request', lambda *a, **k: httpx.Response(200, json={
        'task_id': 'paid/18', 'status': 'completed', 'metadata': {'url': 'https://api.xjzapi.cc/v1/videos/paid%2F18/content'}}))
    job = XiaojuziVideo().poll_job('paid/18', {}, context())
    assert job.state == 'completed'
    assert base64.b64decode(job.result['videos'][0]['b64_json']) == payload
    assert 'url' not in job.result['videos'][0]
    assert calls[0][2]['headers'] == {'Authorization': 'Bearer test-key'}
    assert calls[0][2]['follow_redirects'] is False
    assert 'test-key' not in str(job.result)


@pytest.mark.parametrize('status,headers,content', [
    (401, {}, b'private'), (302, {'Location': 'https://other.example/steal'}, b''),
    (200, {'Content-Type': 'text/html'}, b'<html>private</html>'),
    (200, {'Content-Type': 'video/mp4'}, b'not-video'),
    (200, {'Content-Type': 'video/mp4', 'Content-Length': str(65 * 1024 * 1024)}, b''),
    (200, {'Content-Type': 'video/mp4', 'Content-Length': '100'}, b'\x00\x00\x00\x18ftypmp42'),
])
def test_content_failures_retry_existing_task_and_never_redirect_credentials(monkeypatch, status, headers, content):
    from contextlib import contextmanager
    @contextmanager
    def stream(*args, **kwargs):
        assert kwargs['follow_redirects'] is False
        yield httpx.Response(status, headers=headers, content=content)
    monkeypatch.setattr(httpx, 'stream', stream)
    with pytest.raises(BusinessException) as exc:
        XiaojuziVideo()._video_output('https://api.xjzapi.cc/v1/videos/task1/content', 'task1')
    assert exc.value.status_code == 502
    assert exc.value.provider_error['provider_task_id'] == 'task1'
    assert 'test-key' not in str(exc.value)


def test_public_content_never_gets_provider_credentials(monkeypatch):
    monkeypatch.setattr(httpx, 'stream', lambda *a, **kw: pytest.fail('Do not send credentials to external URL'))
    assert XiaojuziVideo()._video_output('https://cdn.example/video.mp4', 'task1') == {'url': 'https://cdn.example/video.mp4'}


def test_inline_mp4_is_only_accepted_from_explicit_provider():
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
    from pydantic import ValidationError
    data = dict(model='test', videos=[{'b64_json': 'ZGF0YQ==', 'mime_type': 'video/mp4'}])
    VideoGenerateResponse(provider_name='xiaojuzi', **data)
    with pytest.raises(ValidationError):
        VideoGenerateResponse(provider_name='unknown', **data)


def test_full_route_uses_documented_video_contract_and_per_second_usage(monkeypatch):
    calls = []
    monkeypatch.setattr(httpx, "request", lambda method, url, **kwargs: calls.append((method, url, kwargs)) or httpx.Response(
        200, json={"task_id": "full-1", "status": "completed", "metadata": {"url": "https://cdn.example/full.mp4"}}
    ))
    adapter = XiaojuziFullVideo()
    req = VideoGenerateRequest(model=XiaojuziFullVideo.MODEL_CODE, prompt="产品展示", duration=12,
                               resolution="1080p", ratio="9:16", fps=30,
                               images=[{"url": "https://example.com/image.jpg"}],
                               videos=["https://example.com/reference.mp4"],
                               audios=["https://example.com/audio.mp3"])
    job = adapter.submit_job(req, full_context())
    assert calls[0][2]["headers"] == {"Authorization": "Bearer test-key"}
    assert calls[0][2]["json"] == {"model": "新上-seedance-2.5-全参", "prompt": "产品展示", "duration": 12,
                                    "resolution": "1080p", "ratio": "9:16",
                                    "images": ["https://example.com/image.jpg"],
                                    "videos": ["https://example.com/reference.mp4"],
                                    "audios": ["https://example.com/audio.mp3"]}
    result = adapter.poll_job(job.provider_task_id, job.provider_state, full_context())
    assert result.result["usage"] == {"output_count": 1, "requested_video_duration": 12}
    assert result.result["provider_metadata"]["billing_mode"] == "per_second"


@pytest.mark.parametrize("params", [
    {"duration": 3}, {"duration": 31}, {"resolution": "4k"}, {"fps": 7}, {"fps": 61},
    {"videos": ["https://example.com/x.mp4"] * 11}, {"images": [{"url": "https://example.com/x.jpg", "role": "first_frame"}]},
    {"generate_audio": False}, {"provider_options": {"foo": "bar"}},
])
def test_full_route_rejects_unsupported_or_out_of_range_parameters(params):
    with pytest.raises(BusinessException):
        XiaojuziFullVideo.build_params(VideoGenerateRequest(model=XiaojuziFullVideo.MODEL_CODE, prompt="P", **params), full_context())
