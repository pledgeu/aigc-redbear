import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("INTEGRATION_MOCK_ENABLED", "true")
os.environ.setdefault("OSS_TRANSFER_MOCK_ENABLED", "true")

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import (
    setup_django,
)  # noqa: E402

setup_django()

from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import (  # noqa: E402
    CanvasGenerationService,
)  # noqa: E402
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
)  # noqa: E402


def canvas_fixture():
    source = {
        "id": "source",
        "type": "video",
        "outputs": {"file_id": 11, "video_url": "https://example.test/owned.mp4"},
    }
    mask = {
        "id": "mask",
        "type": "image",
        "outputs": {"file_id": 12, "image_url": "https://example.test/mask.png"},
    }
    target = {
        "id": "repair",
        "type": "video",
        "config": {
            "model": "video-subtitle-erase",
            "generation_mode": "video_edit",
            "duration": 3,
        },
        "frame_rate": 24,
        "generate_audio": True,
        "inputs": {
            "prompt": "Repair the exact subtitle mask",
            "input_files": [
                {"file_id": 11, "role": "reference_video"},
                {"file_id": 12, "role": "reference_image"},
            ],
        },
    }
    canvas = SimpleNamespace(
        id=1,
        canvas_no="test",
        revision=1,
        nodes=[source, mask, target],
        edges=[
            {"source": "source", "target": "repair", "target_input": "video_url"},
            {"source": "mask", "target": "repair", "target_input": "reference_images"},
        ],
    )
    return canvas, target


def test_subtitle_request_preserves_exact_owned_inputs_and_no_ordinary_params():
    canvas, node = canvas_fixture()
    request = CanvasGenerationService._build_request(canvas, node)
    assert request["model_code"] == "video-subtitle-erase"
    assert request["task_type"] == "video_to_video"
    assert request["params"] == {}
    assert request["input_files"] == [
        {"file_id": 11, "role": "reference_video"},
        {"file_id": 12, "role": "reference_image"},
    ]


def test_subtitle_explicit_ordinary_params_are_rejected():
    canvas, node = canvas_fixture()
    node["config"]["params"] = {"resolution": "720p"}
    with pytest.raises(BusinessException, match="不支持普通生成参数"):
        CanvasGenerationService._build_request(canvas, node)


def test_automatic_subtitle_preserves_only_detection_option():
    canvas, node = canvas_fixture()
    node["inputs"]["input_files"] = [{"file_id": 11, "role": "reference_video"}]
    node["inputs"]["provider_options"] = {"auto_detect": True}
    canvas.edges = canvas.edges[:1]
    request = CanvasGenerationService._build_request(canvas, node)
    assert request["params"] == {"provider_options": {"auto_detect": True}}
    assert request["input_files"] == [{"file_id": 11, "role": "reference_video"}]
