from applications.hidata_aiend.src.config.runtime_settings import settings
from applications.hidata_aiend.src.schema.integration_schema import (
    IntegrationMockGenerateRequest,
)
from applications.hidata_aiend.src.service.integration_service import IntegrationService


def test_media_mock_keeps_capability_contract(monkeypatch) -> None:
    monkeypatch.setattr(settings, "INTEGRATION_MOCK_ENABLED", True)

    result = IntegrationService.generate_mock(
        IntegrationMockGenerateRequest(
            request_id="integration-test-image",
            prompt="雨夜车站",
            capability="image",
        )
    )

    assert result.capability == "image"
    assert result.model == "mock-image-v1"
    assert result.output_url == "https://mock-aiend.local/image/integration-test-image"
