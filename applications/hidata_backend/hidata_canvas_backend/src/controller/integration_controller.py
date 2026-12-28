from fastapi import APIRouter

from applications.hidata_backend.hidata_canvas_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.integration_schema import (
    IntegrationRoundtripRequest,
    IntegrationRoundtripResponse,
    IntegrationStatusResponse,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.integration_service import (
    integration_service,
)

integration_router = APIRouter(
    prefix="/api/canvas/integration",
    tags=["hidata_canvas_backend模块"],
)


@integration_router.get(
    "/status", response_model=ResponseApi[IntegrationStatusResponse]
)
def get_canvas_integration_status():
    return success_response(integration_service.status())


@integration_router.post(
    "/mock/roundtrip",
    response_model=ResponseApi[IntegrationRoundtripResponse],
)
def run_canvas_integration_roundtrip(request: IntegrationRoundtripRequest):
    return success_response(integration_service.roundtrip(request))
