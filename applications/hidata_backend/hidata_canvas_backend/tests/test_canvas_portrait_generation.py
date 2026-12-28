import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("INTEGRATION_MOCK_ENABLED", "true")
os.environ.setdefault("OSS_TRANSFER_MOCK_ENABLED", "true")

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import (  # noqa: E402
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import (  # noqa: E402
    CanvasGenerationService,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
)


def build_canvas(model_code: str, record_id: int = 501):
    return SimpleNamespace(
        nodes=[
            {
                "id": "video-1",
                "type": "video",
                "model": model_code,
                "inputs": {
                    "prompt": "Animate the authorized portrait waving to camera.",
                    "reference_images": ["asset://asset-20260821080000-abcde"],
                    "reference_image_roles": [
                        {
                            "url": "asset://asset-20260821080000-abcde",
                            "role": "reference_image",
                        }
                    ],
                    "input_files": [
                        {
                            "ark_portrait_asset_id": record_id,
                            "role": "reference_image",
                        }
                    ],
                },
                "config": {"model": model_code},
                "duration": 5,
                "resolution": "720p",
            }
        ],
        edges=[],
        id=88,
        canvas_no="canvas-test-88",
        revision=1,
    )


@pytest.mark.parametrize(
    "model_code",
    [
        "doubao-seedance-2-0",
        "oasis-seedance-2-0",
        "moma-seedance-2-0",
    ],
)
def test_canvas_forwards_portrait_record_to_common_backend(model_code: str) -> None:
    canvas = build_canvas(model_code)

    request = CanvasGenerationService._build_request(canvas, canvas.nodes[0])

    assert request["model_code"] == model_code
    assert request["task_type"] == "image_to_video"
    assert request["input_files"] == [
        {"ark_portrait_asset_id": 501, "role": "reference_image"}
    ]


def test_canvas_keeps_regular_file_reference_contract() -> None:
    canvas = build_canvas("doubao-seedance-2-0")
    canvas.nodes[0]["inputs"] = {
        "prompt": "Generate from a regular image reference.",
        "input_files": [{"file_id": 101, "role": "reference_image"}],
    }

    request = CanvasGenerationService._build_request(canvas, canvas.nodes[0])

    assert request["input_files"] == [{"file_id": 101, "role": "reference_image"}]


def test_canvas_rejects_bare_asset_uri_without_portrait_record() -> None:
    canvas = build_canvas("doubao-seedance-2-0")
    canvas.nodes[0]["inputs"].pop("input_files")

    with pytest.raises(BusinessException, match="file_id"):
        CanvasGenerationService._build_request(canvas, canvas.nodes[0])


def test_canvas_deduplicates_portrait_record() -> None:
    canvas = build_canvas("doubao-seedance-2-0")
    canvas.nodes[0]["inputs"]["input_files"].append(
        {"arkPortraitAssetId": 501, "role": "reference_image"}
    )

    request = CanvasGenerationService._build_request(canvas, canvas.nodes[0])

    assert request["input_files"] == [
        {"ark_portrait_asset_id": 501, "role": "reference_image"}
    ]


def test_canvas_maps_multiple_video_urls_to_reference_videos() -> None:
    canvas = build_canvas("doubao-seedance-2-0")
    canvas.nodes[0]["inputs"] = {
        "prompt": "Use two video references to generate a new commercial.",
        "video_urls": [
            {"file_id": 201},
            {"file_id": 202},
        ],
    }

    request = CanvasGenerationService._build_request(canvas, canvas.nodes[0])

    assert request["task_type"] == "video_to_video"
    assert request["input_files"] == [
        {"file_id": 201, "role": "reference_video"},
        {"file_id": 202, "role": "reference_video"},
    ]


def test_canvas_keeps_explicit_input_video_as_single_primary_video() -> None:
    canvas = build_canvas("doubao-seedance-2-0")
    canvas.nodes[0]["inputs"] = {
        "prompt": "Edit the primary source video.",
        "input_video": {"file_id": 301},
    }

    request = CanvasGenerationService._build_request(canvas, canvas.nodes[0])

    assert request["task_type"] == "video_to_video"
    assert request["input_files"] == [{"file_id": 301, "role": "input_video"}]


@pytest.mark.parametrize("port", ["video_url", "replacement_source"])
def test_outfit_swap_submits_numbered_images_and_original_video_after_module_changes(port):
    canvas = build_canvas("minimax-h3")
    node = canvas.nodes[0]
    image_ids = [123, 101, 130, 112]
    snapshot = {
        "images": [{"url": f"/api/upload/content/{i}"} for i in image_ids],
        "video": {"url": "/api/upload/content/140"},
    }
    node["data"] = {"elementReplacementSource": snapshot, "elementReplacementOwner": "module"}
    node["inputs"] = {"prompt": "依次换上图片1到图片4的服装"}
    canvas.nodes.append({"id": "module", "type": "video", "outputs": {"file_id": 141}})
    canvas.edges.append({"source": "module", "target": node["id"], "target_input": port})

    request = CanvasGenerationService._build_request(canvas, node)
    assert request["task_type"] == "video_to_video"
    assert request["input_files"] == [
        *[{"file_id": i, "role": "reference_image"} for i in image_ids],
        {"file_id": 140, "role": "reference_video"},
    ]

    snapshot["images"][1] = {}
    with pytest.raises(BusinessException, match="替换素材缺少 file_id"):
        CanvasGenerationService._build_request(canvas, node)
