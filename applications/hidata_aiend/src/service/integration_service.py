from applications.hidata_aiend.src.config.runtime_settings import settings
from applications.hidata_aiend.src.schema.integration_schema import (
    IntegrationHealthResponse,
    IntegrationMockGenerateRequest,
    IntegrationMockGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class IntegrationService:
    """Expose dependency-free checks for service-to-service integration."""

    @staticmethod
    def health() -> IntegrationHealthResponse:
        return IntegrationHealthResponse(
            environment=(settings.APP_ENV or "production").strip().lower(),
            mock_enabled=settings.INTEGRATION_MOCK_ENABLED,
        )

    @staticmethod
    def generate_mock(
        request: IntegrationMockGenerateRequest,
    ) -> IntegrationMockGenerateResponse:
        if not settings.INTEGRATION_MOCK_ENABLED:
            raise BusinessException(
                message="AIEND联调Mock未启用",
                status_code=404,
                code=404,
            )

        prompt = request.prompt.strip()
        if not prompt:
            raise BusinessException(message="prompt不能为空", status_code=422, code=422)

        return IntegrationMockGenerateResponse(
            request_id=request.request_id,
            capability=request.capability,
            model=f"mock-{request.capability}-v1",
            output_text=f"AIEND Mock 已接收：{prompt}",
            output_url=(
                f"https://mock-aiend.local/{request.capability}/{request.request_id}"
                if request.capability in {"image", "video"}
                else None
            ),
        )


integration_service = IntegrationService()
