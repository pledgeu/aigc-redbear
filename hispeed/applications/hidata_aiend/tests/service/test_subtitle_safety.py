import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from applications.hidata_aiend.src.service.subtitle_auto_service import (
    classify_ocr_candidates,
)
from applications.hidata_backend.shared.media import video_subtitle_service as soft
from applications.hidata_backend.shared.media.errors import (
    MediaProcessingError as BusinessException,
)
from applications.hidata_backend.shared.media.subtitle_mask_service import (
    normalize_subtitle_mask,
)


def png(mode="RGB", color="black", box=(20, 80, 80, 90)):
    image = Image.new(mode, (100, 100), color)
    if box:
        ImageDraw.Draw(image).rectangle(box, fill="white")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_mask_keeps_source_coordinates_and_hash():
    _, report = normalize_subtitle_mask(png(), padding=0, expected_size=(100, 100))
    assert report["bbox"] == [20, 80, 81, 91]
    assert report["source_size_checked"] is True
    assert len(report["sha256"]) == 64


@pytest.mark.parametrize(
    "content,size",
    [
        (png(box=None), (100, 100)),
        (png(color="white", box=None), (100, 100)),
        (png(color="red"), (100, 100)),
        (png(), (120, 120)),
        (png(mode="RGBA", color=(0, 0, 0, 0)), (100, 100)),
    ],
)
def test_unsafe_or_misaligned_mask_rejected(content, size):
    with pytest.raises(BusinessException):
        normalize_subtitle_mask(content, expected_size=size)


@pytest.mark.parametrize(
    "parsed",
    [
        {"uncertain": True},
        {"frames": [{"index": 0, "subtitle_ids": [99]}]},
        {"frames": [{"index": 0, "subtitle_ids": [0, 0]}]},
        {"frames": []},
    ],
)
def test_ocr_classification_cannot_invent_or_duplicate_coordinates(parsed):
    batch = [
        (
            Path("frame.jpg"),
            [{"text": "你好", "bbox": [0.1, 0.8, 0.9, 0.9], "confidence": 0.9}],
        )
    ]
    with pytest.raises(ValueError):
        classify_ocr_candidates(parsed, batch)


def test_soft_subtitle_copy_never_claims_to_remove_burned_text(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"local test media")
    output = tmp_path / "clean.mp4"
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if args[0] == "ffprobe":
            return SimpleNamespace(
                stdout=json.dumps(
                    {"streams": [{"codec_type": "video"}, {"codec_type": "subtitle"}]}
                )
            )
        Path(args[-1]).write_bytes(b"complete result")
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(soft.subprocess, "run", run)
    monkeypatch.setattr(soft, "media_executable", lambda name: name)
    soft.remove_soft_subtitles(source, output)
    assert output.read_bytes() == b"complete result"
    assert ["-map", "-0:s"] == calls[1][
        calls[1].index("-0:s") - 1 : calls[1].index("-0:s") + 1
    ]
    assert "copy" in calls[1]
    with pytest.raises(FileExistsError):
        soft.remove_soft_subtitles(source, output)


def test_video_without_soft_subtitle_does_not_start_ffmpeg(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"test")
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(
            stdout=json.dumps({"streams": [{"codec_type": "video"}]})
        )

    monkeypatch.setattr(soft.subprocess, "run", run)
    monkeypatch.setattr(soft, "media_executable", lambda name: name)
    with pytest.raises(ValueError, match="软字幕"):
        soft.remove_soft_subtitles(source, tmp_path / "clean.mp4")
    assert len(calls) == 1
