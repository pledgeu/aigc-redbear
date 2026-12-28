from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema, GenerateTaskInputFileSchema
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


MODEL = SimpleNamespace(provider=SimpleNamespace(code="jinchuan"), code="jinchuan-seedance-2-5", name="SD2.5", model_type="video",
                        input_types=["text", "image", "video", "audio"], output_types=["video"],
                        default_params={}, pricing_config={})


def test_sd25_catalog_matches_provider_without_changing_ark_model():
    limits = get_model_capabilities(MODEL.code)
    assert limits["max_reference_videos"] == 10
    assert "video_to_video" in limits["modes"]
    assert limits["max_reference_images"] == 30
    assert limits["max_reference_audios"] == 10
    assert limits["max_reference_materials"] == 50
    assert limits["prompt_max_length"] == 15000
    assert get_model_capabilities("doubao-seedance-2-5")["max_reference_videos"] == 10


@pytest.mark.parametrize("task_type", ["video_to_video", "image_to_video"])
@pytest.mark.parametrize("role", ["input_video", "reference_video"])
def test_old_browser_video_requests_pass_capability_preflight(task_type, role):
    inputs = [GenerateTaskInputFileSchema(file_id=1, role="reference_image"),
              GenerateTaskInputFileSchema(file_id=2, role=role)]
    GenerateService._validate_model_capabilities(MODEL, task_type, inputs)


def test_long_prompt_is_rejected_before_file_access_or_quote(monkeypatch):
    monkeypatch.setattr(model_access_service, "select_generation_model", lambda *args, **kwargs: MODEL)
    request = GenerateTaskCreateSchema(model_code=MODEL.code, task_type="image_to_video", prompt="字" * 15001,
        input_files=[GenerateTaskInputFileSchema(file_id=1, role="reference_image")])
    with pytest.raises(BusinessException, match="提示词最多支持15000"):
        GenerateService._prepare_generation_request(1, request)


def test_sd25_keeps_image_audio_and_frame_requests():
    for inputs in [[], [GenerateTaskInputFileSchema(file_id=1, role="first_frame")],
                   [GenerateTaskInputFileSchema(file_id=1, role="reference_image"),
                    GenerateTaskInputFileSchema(file_id=2, role="reference_audio")]]:
        GenerateService._validate_model_capabilities(MODEL, "image_to_video" if inputs else "text_to_video", inputs)
