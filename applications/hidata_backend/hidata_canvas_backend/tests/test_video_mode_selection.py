from types import SimpleNamespace

import pytest
from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import CanvasGenerationService, BusinessException


@pytest.mark.parametrize("mode,count", [("text_to_video", 0), ("first_frame", 1), ("first_last", 2), ("omni_reference", 5)])
def test_selected_video_mode_controls_which_connected_images_are_sent(mode, count):
    sources = [{"id": str(i), "type": "image", "outputs": {"file_id": i}} for i in range(1, 6)]
    edges = [{"source": s["id"], "target": "v", "target_input": "reference_images"} for s in sources]
    roles = ["first_frame", "last_frame"] if mode.startswith("first") else ["reference_image"] * 5
    refs = [{"url": f"/api/upload/content/{5-i}", "role": role} for i, role in enumerate(roles[:count])]
    node = {"type": "video", "id": "v", "config": {"generation_mode": "omni_reference"},
            "inputs": {"prompt": "A pond", "model": "alibailian-happywan", "generation_mode": mode,
                       "reference_images": [r["url"] for r in refs], "reference_image_roles": refs, "video_urls": []}}
    canvas = SimpleNamespace(nodes=[*sources, node], edges=edges, id=1, canvas_no="demo", revision=2)
    if mode == "text_to_video":
        with pytest.raises(BusinessException, match="已连接参考图"):
            CanvasGenerationService._build_request(canvas, node)
        assert len(canvas.edges) == 5
        canvas.edges = []
    request = CanvasGenerationService._build_request(canvas, node)
    assert request["params"]["generation_mode"] == mode
    assert request["input_files"] == [{"file_id": 5-i, "role": role} for i,role in enumerate(roles[:count])]
    assert request["task_type"] == ("image_to_video" if count else "text_to_video")
    assert len(canvas.edges) == (5 if count else 0)


@pytest.mark.parametrize(("visuals", "task_type"), [
    ({}, "text_to_video"),
    ({"image": ["/api/upload/content/31"]}, "image_to_video"),
    ({"video_urls": ["/api/upload/content/32"]}, "video_to_video"),
])
@pytest.mark.parametrize("code", ["dreamkey-seedance-2-5", "hispeed-seedance-2-5"])
def test_seedance_canvas_sends_ordered_audio_references_once(visuals, task_type, code):
    audio = ["/api/upload/content/12", "/api/upload/content/11"]
    node = {"type": "video", "id": "v", "inputs": {
        "model": code, "prompt": "A pond", "generation_mode": "omni_reference",
        "audio_url": audio[0], "audio_urls": audio, **visuals,
    }}
    canvas = SimpleNamespace(nodes=[node], edges=[], id=1, canvas_no="demo", revision=2)
    if code == "hispeed-seedance-2-5":
        node["frame_rate"] = 24
    request = CanvasGenerationService._build_request(canvas, node)
    assert request["model_code"] == code
    assert "fps" not in request["params"]
    assert request["task_type"] == task_type
    assert [item["file_id"] for item in request["input_files"] if item["role"] == "reference_audio"] == [12, 11]


@pytest.mark.parametrize("code", ["dreamkey-seedance-2-5", "hispeed-seedance-2-5"])
def test_seedance_canvas_rejects_stale_frame_mode_instead_of_discarding_audio(code):
    node = {"type": "video", "id": "v", "inputs": {
        "model": code, "prompt": "A pond", "generation_mode": "first_frame",
        "reference_image_roles": [{"role": "first_frame", "url": "/api/upload/content/31"}],
        "audio_urls": ["/api/upload/content/12"],
    }}
    canvas = SimpleNamespace(nodes=[node], edges=[], id=1, canvas_no="demo", revision=2)
    with pytest.raises(BusinessException, match="全能参考"):
        CanvasGenerationService._build_request(canvas, node)
