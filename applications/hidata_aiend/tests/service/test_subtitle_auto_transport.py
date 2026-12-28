from types import SimpleNamespace

from applications.hidata_aiend.src.provider.wavespeed.ws_video import ws_video as module
from applications.hidata_aiend.src.service import subtitle_auto_service


def test_automatic_submit_snapshots_mask_and_poll_never_resubmits(monkeypatch):
    calls = []
    state = {"version": 1, "source_url": "https://saved.test/video.mp4", "source_sha256": "hash", "mask_base64": "bWFzaw=="}
    monkeypatch.setattr(subtitle_auto_service, "prepare_auto_subtitles", lambda url, client: (b"mask", {"bbox": [1, 2, 3, 4]}, state))
    def upload(file, **kwargs):
        assert file.read() == b"mask"
        return "https://saved.test/mask.png"
    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"id": "job-1", "status": "completed", "outputs": ["https://saved.test/result.mp4"]}
    monkeypatch.setattr(module.ws_client, "upload", upload)
    monkeypatch.setattr(module.ws_client, "request", request)
    request_data = SimpleNamespace(videos=["https://owned.test/video.mp4"], images=[], audios=[], provider_options={"auto_detect": True}, prompt="erase subtitles", **{key: None for key in ["ratio", "resolution", "duration", "fps", "seed", "generate_audio", "watermark", "guidance_scale", "negative_prompt"]})
    context = SimpleNamespace(model_code="video-subtitle-erase", model_id="wavespeed-ai/video-inpaint", provider_code="wavespeed")
    job = module.WsVideo().submit_job(request_data, context)
    assert job.provider_state["automatic_repair"] == state
    assert calls[0][2]["json"]["mask_image"] == "https://saved.test/mask.png"
    result = module.WsVideo().poll_job(job.provider_task_id, job.provider_state, context)
    assert result.state == "completed"
    assert [call[0] for call in calls] == ["POST", "GET"]


def test_checkpoint_upload_uses_bytes_not_local_filename(tmp_path):
    path = tmp_path / "frame.jpg"
    path.write_bytes(b"jpeg-bytes")
    def upload(stream, **kwargs):
        assert stream.read() == b"jpeg-bytes"
        return "https://saved.test/frame.jpg"
    assert subtitle_auto_service.upload_local_media(SimpleNamespace(upload=upload), path, timeout=30).endswith("frame.jpg")
