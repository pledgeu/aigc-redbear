import base64
import hashlib
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.service import media_tool_preflight as preflight
from applications.hidata_backend.hidata_common_backend.src.service import subtitle_finalize_service as finalize
from applications.hidata_backend.shared.media import subtitle_mask_service, subtitle_output_service


def video():
    return {"role": "reference_video", "public_url": "https://owned.test/source.mp4", "file_size": 12}


def test_automatic_preflight_keeps_owned_video_and_rejects_mixed_mask(monkeypatch):
    monkeypatch.setattr(preflight, "media_executable", lambda name: name)
    monkeypatch.setattr(subtitle_mask_service, "download_public_media", lambda url, **kw: kw["destination"].write(b"source"))
    monkeypatch.setattr(subtitle_output_service, "inspect_video", lambda path: {"width": 1280, "height": 720, "duration": 8, "frames": 240})
    files = [video()]
    preflight.validate_media_tool_inputs("video-subtitle-erase", "video_to_video", {"provider_options": {"auto_detect": True}}, files)
    assert files[0]["subtitle_preflight"]["duration"] == 8
    with pytest.raises(Exception, match="精准蒙版"):
        preflight.validate_media_tool_inputs("video-subtitle-erase", "video_to_video", {"provider_options": {"auto_detect": True}}, [video(), {"role": "reference_image"}])


@pytest.mark.parametrize("changed", [False, True])
def test_recovered_auto_job_uses_durable_mask_and_checks_source_hash(monkeypatch, changed):
    state = {"version": 1, "source_url": "https://checkpoint.test/source.mp4", "source_sha256": hashlib.sha256(b"source").hexdigest(), "mask_base64": base64.b64encode(b"exact-mask").decode()}
    task = SimpleNamespace(input_files=[video()], params={"provider_options": {"auto_detect": True}}, result_summary={"_provider_job": {"provider_state": {"automatic_repair": state}}})
    def download(url, **kwargs):
        kwargs["destination"].write(b"changed" if changed else b"source")
    def compose(source, repaired, mask, output):
        assert mask.read_bytes() == b"exact-mask"
        output.write_bytes(b"verified")
        return {"output": str(output), "audio_tracks_preserved": 1}
    monkeypatch.setattr(finalize, "download_public_media", download)
    monkeypatch.setattr(finalize, "finalize_subtitle_repair", compose)
    if changed:
        with pytest.raises(ValueError, match="内容发生变化"):
            with finalize.verified_subtitle_media(task, "https://provider.test/result.mp4"):
                pytest.fail("changed source cannot publish")
    else:
        with finalize.verified_subtitle_media(task, "https://provider.test/result.mp4") as (output, report):
            assert output.read_bytes() == b"verified"
            assert report["audio_tracks_preserved"] == 1


def test_missing_automatic_checkpoint_is_never_published():
    task = SimpleNamespace(input_files=[video()], params={"provider_options": {"auto_detect": True}})
    with pytest.raises(ValueError, match="持久化"):
        with finalize.verified_subtitle_media(task, "https://provider.test/result.mp4"):
            pytest.fail("missing mask")
