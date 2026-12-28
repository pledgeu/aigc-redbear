from fastapi import APIRouter, Depends

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.schema.internal_media_schema import (
    InternalMediaResolveRequest,
    InternalMediaResolveResponse,
)
from applications.hidata_backend.hidata_common_backend.src.service.internal_media_service import (
    internal_media_service,
)
from applications.hidata_backend.hidata_common_backend.src.utils.internal_service_auth import (
    require_internal_service,
)

internal_media_router = APIRouter(
    prefix="/internal/media",
    tags=["hidata_common_backend internal media"],
    dependencies=[Depends(require_internal_service)],
)


@internal_media_router.post(
    "/files/resolve",
    response_model=ResponseApi[InternalMediaResolveResponse],
    summary="Resolve owned files for an internal backend",
)
@django_db_connection
def resolve_internal_files(request: InternalMediaResolveRequest):
    return success_response(data=internal_media_service.resolve(request))
