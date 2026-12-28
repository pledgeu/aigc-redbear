import pytest

from applications.hidata_backend.shared.media.runtime import media_executable


def test_explicit_executable_resolves_without_global_path(tmp_path, monkeypatch):
    executable = tmp_path / "ffmpeg.exe"
    executable.write_bytes(b"test executable placeholder")
    monkeypatch.setenv("MEDIA_FFMPEG_PATH", str(executable))
    monkeypatch.setattr(
        "shutil.which", lambda name: pytest.fail("explicit path must win")
    )
    assert media_executable("ffmpeg") == str(executable)


def test_invalid_explicit_path_does_not_silently_fall_back(monkeypatch):
    monkeypatch.setenv("MEDIA_FFPROBE_PATH", "relative/probe.exe")
    with pytest.raises(ValueError, match="绝对"):
        media_executable("ffprobe")


def test_unavailable_binary_fails_before_paid_work(monkeypatch):
    monkeypatch.delenv("MEDIA_FFMPEG_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(ValueError, match="缺少"):
        media_executable("ffmpeg")
