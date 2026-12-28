import io

import pytest
from PIL import Image

from applications.hidata_backend.hidata_common_backend.src.service.media_tool_preflight import (
    validate_media_tool_inputs,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.shared.media import subtitle_mask_service


def png(size=(32, 32), color="black"):
    stream = io.BytesIO()
    image = Image.new("RGBA", size, color)
    image.save(stream, format="PNG")
    return stream.getvalue()


@pytest.mark.parametrize(
    "mask", [png(), png((16, 16), "white"), png(color=(255, 255, 255, 0))]
)
def test_erase_bad_mask_is_rejected_before_any_paid_task(monkeypatch, mask):
    values = iter([png(color="red"), mask])
    monkeypatch.setattr(
        subtitle_mask_service,
        "download_public_media",
        lambda *args, **kwargs: next(values),
    )
    with pytest.raises(BusinessException):
        validate_media_tool_inputs(
            "ws-image-erase",
            "image_to_image",
            {},
            [
                {"role": "reference_image", "public_url": "https://media/source"},
                {"role": "reference_image", "public_url": "https://media/mask"},
            ],
        )


def test_erase_valid_coordinate_mask_passes(monkeypatch):
    values = iter([png(color="red"), png(color="white")])
    monkeypatch.setattr(
        subtitle_mask_service,
        "download_public_media",
        lambda *args, **kwargs: next(values),
    )
    validate_media_tool_inputs(
        "ws-image-erase",
        "image_to_image",
        {},
        [
            {"role": "reference_image", "public_url": "https://media/source"},
            {"role": "reference_image", "public_url": "https://media/mask"},
        ],
    )


def test_video_dependency_failure_happens_before_download(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import (
        media_tool_preflight,
    )

    def unavailable(name):
        raise ValueError("missing executable")

    monkeypatch.setattr(media_tool_preflight, "media_executable", unavailable)
    monkeypatch.setattr(
        subtitle_mask_service,
        "download_public_media",
        lambda *args, **kwargs: pytest.fail("must reject before media read"),
    )
    with pytest.raises(BusinessException, match="FFmpeg"):
        validate_media_tool_inputs("video-subtitle-erase", "video_to_video", {}, [])
