"""Contract-only provider verification. No network, credentials or database."""

from types import SimpleNamespace

import pytest
import requests

from applications.hidata_aiend.src.provider.azure_openai.azure_image import AzureImage
from applications.hidata_aiend.src.provider.azure_openai.azure_text import AzureText
from applications.hidata_aiend.src.provider.rayix.rayix_minimax import RayixMiniMax
from applications.hidata_aiend.src.provider.rayix.rayix_transport import RayixTransport
from applications.hidata_aiend.src.provider.rayix.rayix_video import RayixVideo
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.text_schema import TextGenerateRequest
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("Unexpected real network")

    monkeypatch.setattr(requests, "request", fail)
    monkeypatch.setattr(requests, "post", fail)
    monkeypatch.setattr(requests, "get", fail)


def context(provider, code):
    return ProviderContext(provider, code, "deployment-id")


def test_azure_sync_result_is_durable_and_never_polled(monkeypatch):
    monkeypatch.setattr(
        AzureImage,
        "connection_config",
        lambda *args: ("https://azure.example", "test", "version"),
    )
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(
            status_code=200,
            headers={"apim-request-id": "request-1"},
            json=lambda: {
                "data": [{"b64_json": "aGVsbG8="}],
                "usage": {"total_tokens": 5},
            },
        )

    monkeypatch.setattr(requests, "post", post)
    adapter = AzureImage()
    result = adapter.submit_job(
        ImageGenerateRequest(
            model="azure_openai/azure-gpt-image-2-text-to-image", prompt="hello"
        ),
        context("azure_openai", "azure-gpt-image-2-text-to-image"),
    )
    assert result.state == "completed" and result.provider_task_id == "request-1"
    assert result.result["images"][0]["b64_json"] == "aGVsbG8="
    assert calls[0][1]["allow_redirects"] is False
    with pytest.raises(BusinessException):
        adapter.poll_job(
            result.provider_task_id,
            {},
            context("azure_openai", "azure-gpt-image-2-text-to-image"),
        )
    assert len(calls) == 1


def test_azure_unknown_submit_no_retry(monkeypatch):
    monkeypatch.setattr(
        AzureImage,
        "connection_config",
        lambda *args: ("https://azure.example", "test", "version"),
    )
    calls = []

    def post(*args, **kwargs):
        calls.append(1)
        raise requests.Timeout("ambiguous")

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(BusinessException, match="停止自动重复提交") as error:
        AzureImage().submit_job(
            ImageGenerateRequest(
                model="azure-gpt-image-2-text-to-image", prompt="hello"
            ),
            context("azure_openai", "azure-gpt-image-2-text-to-image"),
        )
    assert error.value.status_code == 424 and calls == [1]


@pytest.mark.parametrize("size,ratio", [("1k", "16:9"), ("2k", "1:1"), ("4k", "21:9")])
def test_azure_size_bounded(size, ratio):
    width, height = map(int, AzureImage.resolve_size(size, ratio).split("x"))
    assert width % 16 == height % 16 == 0
    assert width * height <= 8294400


def test_azure_edit_never_silently_drops_reference():
    with pytest.raises(BusinessException):
        AzureImage.build_params(
            ImageGenerateRequest(model="azure-gpt-image-2-image-edit", prompt="hello"),
            context("azure_openai", "azure-gpt-image-2-image-edit"),
        )


def test_astra_sampling_only_explicit_and_cache_billing(monkeypatch):
    params = AzureText.build_params(
        TextGenerateRequest(model="gpt-6-astra", prompt="hello"),
        context("azure_openai", "gpt-6-astra"),
    )
    assert "temperature" not in params and params["reasoning_effort"] == "low"
    monkeypatch.setattr(
        AzureImage,
        "connection_config",
        lambda *args: ("https://azure.example", "test", "version"),
    )
    monkeypatch.setattr(
        requests,
        "post",
        lambda *a, **kw: SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "done"}}],
                "usage": {
                    "prompt_tokens": 100,
                    "prompt_tokens_details": {"cache_write_tokens": 20},
                },
            },
        ),
    )
    result = AzureText().generate(
        TextGenerateRequest(model="gpt-6-astra", prompt="hello"),
        context("azure_openai", "gpt-6-astra"),
    )
    assert result.content == "done" and result.usage["billing_input_tokens"] == 80


def test_rayix_seedance_poll_only_get_and_task_id_guard(monkeypatch):
    adapter = RayixVideo()
    calls = []
    task = {
        "id": "job/1",
        "status": "succeeded",
        "content": {"video_url": "https://cdn.example/output.mp4"},
    }

    def request(method, path, **kwargs):
        calls.append((method, path))
        return task

    monkeypatch.setattr(adapter, "_request", request)
    result = adapter.poll_job("job/1", {}, context("rayix", "rayix-seedance-2-0"))
    assert result.state == "completed" and calls == [
        ("GET", "/ark/v3/contents/generations/tasks/job%2F1")
    ]
    task["id"] = "other"
    with pytest.raises(BusinessException, match="不匹配"):
        adapter.poll_job("job/1", {}, context("rayix", "rayix-seedance-2-0"))


def test_rayix_minimax_768_only_and_durable_result(monkeypatch):
    adapter = RayixMiniMax()
    request = VideoGenerateRequest(model="rayix-minimax-h3", prompt="hello", duration=5)
    payload = adapter._build_request_params(
        request, context("rayix", "rayix-minimax-h3")
    )
    assert payload["resolution"] == "768P"
    with pytest.raises(BusinessException):
        adapter._build_request_params(
            request.model_copy(update={"resolution": "2k"}),
            context("rayix", "rayix-minimax-h3"),
        )
    calls = []

    def remote(method, path, **kwargs):
        calls.append(method)
        return {
            "task": {
                "id": "job-1",
                "status": "succeeded",
                "content": {"url": "https://cdn.example/video.mp4"},
                "duration": 5,
                "resolution": "768P",
            }
        }

    monkeypatch.setattr(adapter.client, "request", remote)
    result = adapter.poll_job(
        "job-1", {"requested_duration": 5}, context("rayix", "rayix-minimax-h3")
    )
    assert result.state == "completed" and calls == ["GET"]


def test_rayix_transport_never_retries_or_redirects(monkeypatch):
    monkeypatch.setenv("RAYIX_ENDPOINT", "https://rayix.example")
    monkeypatch.setenv("RAYIX_API_KEY", "test-key")
    calls = []

    def fail(*args, **kwargs):
        calls.append(kwargs)
        raise requests.Timeout("ambiguous")

    monkeypatch.setattr(requests, "request", fail)
    with pytest.raises(BusinessException, match="未自动重复提交") as error:
        RayixTransport().request("POST", "/ark/v3/contents/generations/tasks", json={})
    assert (
        len(calls) == 1
        and calls[0]["allow_redirects"] is False
        and error.value.status_code == 424
    )


def test_registry_routes_rayix_minimax_to_its_own_protocol(monkeypatch):
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    monkeypatch.setenv("RAYIX_MINIMAX_H3_MODEL", "MiniMax-H3")
    handler, resolved = VideoFactory().get_model("rayix/rayix-minimax-h3")
    assert isinstance(handler, RayixMiniMax)
    assert resolved.provider_code == "rayix"
    assert resolved.model_code == "rayix-minimax-h3"


def test_oasis_preserves_native_portraits_and_legacy_poll_transport(monkeypatch):
    from applications.hidata_aiend.src.provider.oasis.oas_video.oas_video import OasVideo, oas_client
    adapter = OasVideo()
    calls = []
    def remote(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"id": "legacy-job", "status": "processing"}
    monkeypatch.setattr(oas_client, "request", remote)
    request = VideoGenerateRequest(model="oasis-seedance-2-0", prompt="hello", images=[{"url":"asset://asset-authorized", "role":"first_frame"}])
    ctx = context("oasis", "oasis-seedance-2-0")
    job = adapter.submit_job(request, ctx)
    assert calls[0][1] == adapter.NATIVE_CONTENT_CREATE_PATH
    assert calls[0][2]["json"]["content"][1]["role"] == "first_frame"
    assert job.provider_state[adapter.TRANSPORT_STATE_KEY] == adapter.NATIVE_CONTENT_TRANSPORT
    adapter.poll_job("legacy-job", {}, ctx)
    assert calls[1][1] == adapter.NATIVE_CONTENT_CREATE_PATH + "/legacy-job"
