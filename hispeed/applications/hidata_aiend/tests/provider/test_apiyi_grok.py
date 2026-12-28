import base64
import io

import httpx
import pytest
from PIL import Image

from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.provider.apiyi import grok
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture
def gateway(monkeypatch):
    def install(handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(grok.httpx, "stream", client.stream)
        monkeypatch.setenv("APIYI_BASE_URL", "https://gateway.example")
        monkeypatch.setenv("APIYI_GROK_OFFICIAL_KEY", "official-fixture")
        monkeypatch.setenv("APIYI_GROK_REVERSE_KEY", "reverse-fixture")
    return install


@pytest.mark.parametrize("model,refs", [("grok-image", 0), ("grok-image-2-0", 0), ("grok-image-quality", 2)])
def test_grok_image_route_and_format(model, refs, gateway, monkeypatch):
    original = io.BytesIO()
    Image.new("RGB", (8, 8), "blue").save(original, format="JPEG")
    blob = original.getvalue()
    def serve(req):
        assert req.url.path == ("/v1/images/edits" if refs else "/v1/images/generations")
        assert req.headers["Authorization"] == "Bearer " + ("reverse-fixture" if refs else "official-fixture")
        if refs:
            assert req.read().count(b'name="image[]"') == refs
            assert b'name="aspect_ratio"' not in req.read()
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(blob).decode()}]})
    gateway(serve)
    monkeypatch.setattr(grok.GrokImage, "download_reference", staticmethod(lambda url: blob))
    adapter, ctx = image_factory.get_model(model)
    image = adapter.generate(ImageGenerateRequest(model=model, prompt="blue mug",
                             images=["https://asset.example/a.jpg"] * refs), ctx)
    assert Image.open(io.BytesIO(base64.b64decode(image.images[0]["b64_json"]))).format == "PNG"


@pytest.mark.parametrize("moderated", [True, False])
def test_grok_video_is_submitted_once_and_content_requires_auth(gateway, moderated):
    calls = []
    video_bytes = b"\x00\x00\x00\x18ftypisom"
    def serve(req):
        calls.append((req.method, req.url.path))
        assert req.headers["Authorization"] == "Bearer official-fixture"
        if req.method == "POST":
            import json
            data = json.loads(req.read())
            assert data["input_reference"] == "https://asset.example/first.png"
            assert data["seconds"] == "3" and data["resolution"] == "1080p"
            return httpx.Response(200, json={"id": "job-1"})
        if req.url.path.endswith("/content"):
            return httpx.Response(200, content=video_bytes)
        return httpx.Response(200, json={"id": "job-1", "status": "completed",
                                        "error": {"code": "moderation_blocked"} if moderated else None})
    gateway(serve)
    adapter, ctx = video_factory.get_model("grok-video-1-5")
    job = adapter.submit_job(VideoGenerateRequest(model=ctx.model_ref, prompt="pan", duration=3, resolution="1080p",
                             images=[{"role": "first_frame", "url": "https://asset.example/first.png"}]), ctx)
    if moderated:
        with pytest.raises(BusinessException, match="审核"):
            adapter.poll_job(job.provider_task_id, job.provider_state, ctx)
        assert len(calls) == 2
    else:
        result = adapter.poll_job(job.provider_task_id, job.provider_state, ctx)
        assert base64.b64decode(result.result["videos"][0]["b64_json"]) == video_bytes
        assert calls[-1] == ("GET", "/v1/videos/job-1/content")
    assert calls.count(("POST", "/v1/videos")) == 1


@pytest.mark.parametrize("suffix,path,options", [
    ("edit", "edit-video", {"resolution": "480p"}), ("extend", "video-extend", {"duration": 10}),
])
def test_wavespeed_source_video_operations(suffix, path, options):
    adapter, ctx = video_factory.get_model("ws-grok-video-" + suffix)
    url = "https://asset.example/source.mp4"
    endpoint, body = adapter.build_request(VideoGenerateRequest(model=ctx.model_ref, prompt="watercolor",
                                           videos=[url], **options), ctx)
    assert endpoint == "x-ai/grok-imagine-video/" + path
    assert body == {"prompt": "watercolor", "video": url, **options}


def test_retired_direct_route_and_unsupported_apiyi_edit_never_submit(gateway):
    gateway(lambda request: pytest.fail("unexpected paid POST"))
    with pytest.raises(BusinessException):
        video_factory.get_model("spacex_ai/grok-video")
    adapter, ctx = video_factory.get_model("grok-video")
    with pytest.raises(BusinessException):
        adapter.submit_job(VideoGenerateRequest(model=ctx.model_ref, prompt="edit",
                           videos=["https://asset.example/v.mp4"]), ctx)
