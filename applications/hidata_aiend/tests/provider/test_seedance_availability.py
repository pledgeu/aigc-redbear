"""Exercise the transport boundary, not a fabricated failover status."""
import httpx
import pytest

from applications.hidata_aiend.src.provider.jinchuan.jinchuan_video import JinchuanVideo
from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import XiaojuziFullVideo
from applications.hidata_aiend.src.provider.rayix.rayix_video import RayixVideo
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(params=[JinchuanVideo, XiaojuziFullVideo, RayixVideo])
def adapter(request, monkeypatch):
    for provider in ("JINCHUAN", "XIAOJUZI", "RAYIX"):
        monkeypatch.setenv(provider + "_API_KEY", "test-key")
        monkeypatch.setenv(provider + "_ENDPOINT", "https://provider.invalid")
    from applications.hidata_aiend.src.provider.rayix import rayix_video as module
    monkeypatch.setattr(module.settings, "RAYIX_API_KEY", "test-key")
    monkeypatch.setattr(module.settings, "RAYIX_ENDPOINT", "https://provider.invalid")
    return request.param()


@pytest.mark.parametrize("error", [httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout])
def test_pre_send_failure_can_immediately_select_backup(adapter, monkeypatch, error):
    def transport(*args, **kwargs):
        raise error("private URL and credentials")
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as raised:
        adapter._request("POST", "/videos")
    assert raised.value.submission_rejected is True
    assert "private" not in str(raised.value)


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ReadError, httpx.WriteTimeout])
def test_post_send_uncertainty_must_not_create_a_second_paid_job(adapter, monkeypatch, error):
    def transport(*args, **kwargs):
        raise error("private URL")
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(BusinessException) as raised:
        adapter._request("POST", "/videos")
    assert raised.value.submission_rejected is False


def test_status_queries_release_workers_quickly(adapter, monkeypatch):
    calls = []
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: calls.append(kw) or httpx.Response(200, json={}))
    adapter._request("GET", "/videos/accepted")
    assert calls[0]["timeout"].connect <= 5
    assert calls[0]["timeout"].read <= 15


@pytest.mark.parametrize("adapter_class", [JinchuanVideo, XiaojuziFullVideo])
@pytest.mark.parametrize("status", [401, 403, 404, 429])
def test_query_endpoint_error_is_not_a_terminal_paid_task(adapter_class, status, monkeypatch):
    for provider in ("JINCHUAN", "XIAOJUZI"):
        monkeypatch.setenv(provider + "_API_KEY", "test-key")
        monkeypatch.setenv(provider + "_ENDPOINT", "https://provider.invalid")
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: httpx.Response(status, json={"error": "unavailable"}))
    with pytest.raises(BusinessException) as raised:
        adapter_class()._request("GET", "/videos/accepted")
    assert raised.value.status_code != 422
    assert not raised.value.submission_rejected


@pytest.mark.parametrize("failure", ["connect", "rate_limit", "accepted"])
def test_ark_async_submission_and_polling_have_no_sdk_retry(failure):
    from volcenginesdkarkruntime import Ark
    from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_video import HsfzVideo
    from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest

    calls = []
    def transport(request):
        calls.append(request)
        if failure == "connect":
            raise httpx.ConnectTimeout("offline")
        if failure == "rate_limit":
            return httpx.Response(429, json={"error": {"code": "TooManyRequests", "message": "busy"}})
        if request.method == "POST":
            return httpx.Response(200, json={"id": "ark-paid"})
        if len(calls) == 3:
            return httpx.Response(200, json={"id": "ark-paid", "status": "succeeded",
                                           "content": {"video_url": "https://cdn.invalid/out.mp4"}})
        return httpx.Response(200, json={"id": "ark-paid", "status": "running"})

    adapter = HsfzVideo()
    with httpx.Client(transport=httpx.MockTransport(transport)) as http:
        adapter.client = Ark(api_key="test", base_url="https://ark.invalid/api/v3", http_client=http, max_retries=0)
        context = ProviderContext(provider_code="huoshanfangzhou", model_code="doubao-seedance-2-0", model_id="doubao-seedance-2-0")
        req = VideoGenerateRequest(model=context.model_code, prompt="A blue ball", duration=5, resolution="720p", ratio="16:9")
        if failure != "accepted":
            with pytest.raises(BusinessException) as raised:
                adapter.submit_job(req, context)
            assert raised.value.submission_rejected
            assert len(calls) == 1
        else:
            job = adapter.submit_job(req, context)
            assert job.provider_task_id == "ark-paid"
            assert len(calls) == 1
            job = adapter.poll_job(job.provider_task_id, job.provider_state, context)
            assert job.state == "processing"
            assert len(calls) == 2
            assert calls[1].extensions["timeout"]["read"] <= 15
            job = adapter.poll_job(job.provider_task_id, job.provider_state, context)
            assert job.state == "completed"
            assert job.result["videos"][0]["url"] == "https://cdn.invalid/out.mp4"
            assert [call.method for call in calls] == ["POST", "GET", "GET"]
