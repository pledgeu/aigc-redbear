from __future__ import annotations

from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()


from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (  # noqa: E402
    GenerateTaskInputFileSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (  # noqa: E402
    GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
)


def test_video_to_video_allows_multiple_reference_videos() -> None:
    GenerateService._validate_input_role_combinations(
        task_type="video_to_video",
        input_files=[
            GenerateTaskInputFileSchema(file_id=201, role="reference_video"),
            GenerateTaskInputFileSchema(file_id=202, role="reference_video"),
            GenerateTaskInputFileSchema(file_id=203, role="reference_video"),
        ],
    )


def test_video_to_video_keeps_input_video_unique() -> None:
    with pytest.raises(BusinessException, match="input_video最多只能传入一个"):
        GenerateService._validate_input_role_combinations(
            task_type="video_to_video",
            input_files=[
                GenerateTaskInputFileSchema(file_id=301, role="input_video"),
                GenerateTaskInputFileSchema(file_id=302, role="input_video"),
            ],
        )
