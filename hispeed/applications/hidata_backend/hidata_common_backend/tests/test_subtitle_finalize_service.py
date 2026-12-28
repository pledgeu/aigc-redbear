from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.service import (
    subtitle_finalize_service as service,
)


def task():
    return SimpleNamespace(
        input_files=[
            {"role": "input_video", "public_url": "https://media.test/source.mp4"},
            {"role": "reference_image", "public_url": "https://media.test/mask.png"},
        ]
    )


def test_only_verified_local_result_is_published_and_temporary_files_removed(
    monkeypatch,
):
    calls = []

    def download(url, **kwargs):
        calls.append(url)
        kwargs["destination"].write(b"media")

    def finalize(source, repaired, mask, output):
        assert all(path.read_bytes() == b"media" for path in (source, repaired, mask))
        output.write_bytes(b"verified-media")
        return {
            "output": str(output),
            "audio_tracks_preserved": 1,
            "visual_review_required": True,
        }

    monkeypatch.setattr(service, "download_public_media", download)
    monkeypatch.setattr(service, "finalize_subtitle_repair", finalize)
    with service.verified_subtitle_media(
        task(), "https://provider.test/repaired.mp4"
    ) as (output, report):
        assert output.read_bytes() == b"verified-media"
        assert "output" not in report
    assert not output.exists()
    assert calls == [
        "https://media.test/source.mp4",
        "https://provider.test/repaired.mp4",
        "https://media.test/mask.png",
    ]


def test_integrity_failure_never_yields_output(monkeypatch):
    monkeypatch.setattr(
        service,
        "download_public_media",
        lambda url, **kwargs: kwargs["destination"].write(b"test"),
    )

    def mismatch(*args):
        raise ValueError("模型结果时间轴不一致")

    monkeypatch.setattr(service, "finalize_subtitle_repair", mismatch)
    with pytest.raises(ValueError, match="时间轴"):
        with service.verified_subtitle_media(
            task(), "https://provider.test/repaired.mp4"
        ):
            pytest.fail("a malformed result must never reach persistence")


def test_missing_durable_mask_is_rejected_before_download(monkeypatch):
    monkeypatch.setattr(
        service,
        "download_public_media",
        lambda *args, **kwargs: pytest.fail(
            "invalid bindings must fail before download"
        ),
    )
    with pytest.raises(ValueError, match="持久文件"):
        with service.verified_subtitle_media(
            SimpleNamespace(input_files=[]), "https://provider.test/repaired.mp4"
        ):
            pytest.fail("cannot publish result without original inputs")
