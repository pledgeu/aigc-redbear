from fastapi import APIRouter

from applications.hidata_aiend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_aiend.src.schema.integration_schema import (
    IntegrationHealthResponse,
    IntegrationMockGenerateRequest,
    IntegrationMockGenerateResponse,
)
from applications.hidata_aiend.src.service.integration_service import (
    integration_service,
)

integration_router = APIRouter(
    prefix="/internal/integration",
    tags=["hidata_aiend内部联调"],
)


@integration_router.get(
    "/health",
    response_model=ResponseApi[IntegrationHealthResponse],
    summary="查询AIEND联调状态",
)
def get_integration_health():
    return success_response(data=integration_service.health())


@integration_router.post(
    "/mock/generate",
    response_model=ResponseApi[IntegrationMockGenerateResponse],
    summary="执行AIEND联调Mock生成",
)
def generate_integration_mock(request: IntegrationMockGenerateRequest):
    return success_response(data=integration_service.generate_mock(request))
