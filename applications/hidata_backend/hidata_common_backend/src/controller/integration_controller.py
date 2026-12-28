from fastapi import APIRouter

from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.schema.integration_schema import (
    IntegrationMockRequest,
    IntegrationMockResponse,
    IntegrationStatusResponse,
)
from applications.hidata_backend.hidata_common_backend.src.service.integration_service import (
    integration_service,
)

integration_router = APIRouter(
    prefix="/api/integration",
    tags=["hidata_common_backend联调"],
)


@integration_router.get(
    "/status",
    response_model=ResponseApi[IntegrationStatusResponse],
    summary="查询common链路联调状态",
)
def get_integration_status():
    return success_response(data=integration_service.get_status())


@integration_router.post(
    "/mock/generate",
    response_model=ResponseApi[IntegrationMockResponse],
    summary="执行common链路Mock生成",
)
def generate_integration_mock(request: IntegrationMockRequest):
    return success_response(data=integration_service.generate_mock(request))
