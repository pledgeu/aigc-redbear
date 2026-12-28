from uuid import uuid4

from applications.hidata_backend.hidata_common_backend.src.client.integration_aiend_client import (
    IntegrationAiendClientError,
    integration_aiend_client,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.integration_schema import (
    IntegrationComponentStatus,
    IntegrationMockRequest,
    IntegrationMockResponse,
    IntegrationStatusResponse,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


class IntegrationService:
    """Coordinate the common application integration boundary."""

    @staticmethod
    def _ensure_enabled() -> None:
        if not settings.INTEGRATION_MOCK_ENABLED:
            raise BusinessException("common后端联调诊断未启用", status_code=404)

    @classmethod
    def get_status(cls) -> IntegrationStatusResponse:
        cls._ensure_enabled()
        components = [
            IntegrationComponentStatus(
                name="hidata_common_backend",
                status="ok",
                url="http://127.0.0.1:8001",
                mock_enabled=settings.INTEGRATION_MOCK_ENABLED,
            ),
            IntegrationComponentStatus(
                name="common_identity_authority",
                status="ok",
                url="http://127.0.0.1:8001/api/auth",
                mock_enabled=settings.INTEGRATION_MOCK_ENABLED,
                message=(
                    f"issuer={settings.JWT_ISSUER}; "
                    "verification=local-signature; "
                    f"audiences={settings.JWT_AUDIENCES}"
                ),
            ),
        ]
        try:
            aiend = integration_aiend_client.health()
            components.append(
                IntegrationComponentStatus(
                    name="hidata_aiend",
                    status="ok",
                    url=settings.HIDATA_AIEND_SERVICE_URL,
                    mock_enabled=bool(aiend.get("mock_enabled")),
                )
            )
        except (IntegrationAiendClientError, RuntimeError) as exc:
            components.append(
                IntegrationComponentStatus(
                    name="hidata_aiend",
                    status="unavailable",
                    url=settings.HIDATA_AIEND_SERVICE_URL,
                    message=str(exc),
                )
            )

        is_ready = all(component.status == "ok" for component in components)
        mock_ready = all(component.mock_enabled is True for component in components)
        return IntegrationStatusResponse(
            chain=("hidata_common_frontend -> hidata_common_backend -> hidata_aiend"),
            status="ok" if is_ready else "degraded",
            mock_enabled=is_ready and mock_ready,
            components=components,
        )

    @classmethod
    def generate_mock(cls, request: IntegrationMockRequest) -> IntegrationMockResponse:
        cls._ensure_enabled()

        trace_id = f"common-{uuid4().hex}"
        try:
            result = integration_aiend_client.generate_mock(
                {
                    "request_id": trace_id,
                    "prompt": request.prompt.strip(),
                    "capability": "text",
                }
            )
        except IntegrationAiendClientError as exc:
            raise BusinessException(
                message=exc.message,
                status_code=exc.status_code,
                code=exc.status_code,
            ) from exc

        return IntegrationMockResponse(
            trace_id=trace_id,
            provider=str(result.get("provider") or "mock"),
            model=str(result.get("model") or "mock-text-v1"),
            output_text=str(result.get("output_text") or ""),
        )


integration_service = IntegrationService()
