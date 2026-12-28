"""Browser delivery uses a verified preview while generation keeps the source."""
from types import SimpleNamespace as NS
import hashlib
import shutil
import subprocess

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.controller import upload_controller as upload


def test_old_content_url_delivers_prepared_video_without_changing_source(monkeypatch):
    original = "hidata_ai/users/6/videos/" + "a" * 32 + ".mp4"
    preview = "hidata_ai/users/6/videos/" + "b" * 32 + ".mp4"
    record = NS(id=19954, user_id=6, status=1, storage_type="oss", storage_path=original,
                public_url="https://media.example/" + original, checksum="original-sha256", file_size=123,
                file_type="video", mime_type="video/mp4", file_name="original.mp4", original_name="original.mp4",
                metadata={"browser_playback": {"version": 1, "source_key": original, "source_checksum": "original-sha256",
                    "source_size": 123, "key": preview, "size": 100, "codec": "h264", "pixel_format": "yuv420p"}})
    monkeypatch.setattr(upload, "_owned_file", lambda *a: record)
    monkeypatch.setattr(upload, "_provider_url", lambda item: "https://media.example/" + item.storage_path)
    monkeypatch.setattr(upload, "django_db_connection", lambda f: f)
    app = FastAPI()
    # Call the undecorated HTTP handler to avoid its connection housekeeping.
    handler = getattr(upload.authenticated_file_content, "__wrapped__", upload.authenticated_file_content)
    app.get("/api/upload/content/{file_id}")(lambda file_id: handler(file_id=int(file_id), user_id=6))
    with TestClient(app) as client:
        response = client.get("/api/upload/content/19954", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "https://media.example/" + preview
    assert record.storage_path == original
    assert record.checksum == "original-sha256"


@pytest.mark.parametrize("change", [
    {"source_checksum": "stale"}, {"source_size": 124}, {"version": 2},
    {"key": "hidata_ai/users/7/videos/" + "b" * 32 + ".mp4"},
    {"key": "https://untrusted.example/movie.mp4"}, {"pixel_format": "yuv444p"},
])
def test_unverified_or_other_users_preview_is_not_used(change):
    from applications.hidata_backend.hidata_common_backend.src.service.video_playback_service import playback_record
    source = "hidata_ai/users/6/videos/" + "a" * 32 + ".mp4"
    preview = {"version": 1, "source_key": source, "source_checksum": "sha", "source_size": 123,
               "key": "hidata_ai/users/6/videos/" + "b" * 32 + ".mp4", "size": 100,
               "codec": "h264", "pixel_format": "yuv420p", **change}
    record = NS(file_type="video", storage_type="oss", user_id=6, storage_path=source,
                checksum="sha", file_size=123, metadata={"browser_playback": preview})
    assert playback_record(record) is record


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires media binaries")
@pytest.mark.parametrize("with_audio", [True, False])
def test_full_range_hevc_becomes_decodable_h264_without_losing_audio(tmp_path, with_audio):
    from applications.hidata_backend.hidata_common_backend.src.service.video_playback_service import encode_preview, _probe
    source, target = tmp_path / "source.mp4", tmp_path / "preview.mp4"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:size=128x192:rate=24"]
    if with_audio:
        command += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100"]
    command += ["-t", "1", "-c:v", "libx265", "-threads", "1", "-x265-params", "pools=1:log-level=error",
                "-pix_fmt", "yuv420p", "-color_range", "pc", "-tag:v", "hvc1", "-c:a", "aac", str(source)]
    subprocess.run(command, capture_output=True, check=True, timeout=20)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    metadata = encode_preview(source, target)
    assert metadata["codec"] == "h264"
    assert metadata["pixel_format"] == "yuv420p"
    assert (metadata["width"], metadata["height"]) == (128, 192)
    assert abs(metadata["duration"] - 1) < .15
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    assert any(s["codec_type"] == "audio" for s in _probe(target)["streams"]) is with_audio
    frame = subprocess.run(["ffmpeg", "-v", "error", "-i", str(target), "-frames:v", "1",
                            "-vf", "scale=8:8", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                           capture_output=True, check=True, timeout=10).stdout
    assert len(frame) == 8 * 8 * 3
    assert sum(frame[::3]) / 64 > 200  # A visible red picture, not audio-only/black.
    assert encode_preview(target, tmp_path / "unused.mp4") is None
