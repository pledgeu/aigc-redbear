"""Reject known video prompt limits before lookup, charging or queueing."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema, GenerateTaskInputFileSchema
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.mark.parametrize("task_type", ["text_to_video", "image_to_video", "video_to_video"])
def test_kling_omni_prompt_limit_before_files_or_wallet(monkeypatch, task_type):
    model = SimpleNamespace(
        provider=SimpleNamespace(code="alibailian"), code="kling-v3-omni", name="可灵V3 Omni",
        model_type="video", input_types=["text", "image", "video"], output_types=["video"],
        default_params={}, pricing_config={},
    )
    monkeypatch.setattr(model_access_service, "select_generation_model", lambda *a, **k: model)
    files = Mock(side_effect=AssertionError("Overlong prompt reached file lookup / task preparation"))
    monkeypatch.setattr(GenerateService, "_validate_input_files", files)
    request = GenerateTaskCreateSchema(
        model_code=model.code, task_type=task_type, prompt="字" * 2501,
        input_files=[] if task_type == "text_to_video" else [
            GenerateTaskInputFileSchema(file_id=1, role="reference_video" if task_type == "video_to_video" else "reference_image")
        ],
    )
    with pytest.raises(BusinessException, match="提示词最多支持2500"):
        GenerateService._prepare_generation_request(1, request)
    files.assert_not_called()
