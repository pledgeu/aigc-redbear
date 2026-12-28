from fastapi import APIRouter, Depends

from applications.hidata_backend.hidata_canvas_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.upload_schema import (
    CanvasUploadConfirmSchema,
    CanvasUploadIssueSchema,
    CanvasUploadResultSchema,
    CanvasUploadSessionSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.upload_service import (
    upload_service,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.jwt_util import (
    get_current_user_id,
)

upload_router = APIRouter(
    prefix="/api/canvas/uploads", tags=["hidata_canvas_backend模块"]
)


@upload_router.post("/issue", response_model=ResponseApi[CanvasUploadSessionSchema])
def issue_upload(
    request: CanvasUploadIssueSchema,
    user_id: int = Depends(get_current_user_id),
):
    return success_response(upload_service.issue(user_id=user_id, request=request))


@upload_router.post("/confirm", response_model=ResponseApi[CanvasUploadResultSchema])
def confirm_upload(
    request: CanvasUploadConfirmSchema,
    user_id: int = Depends(get_current_user_id),
):
    return success_response(upload_service.confirm(user_id=user_id, request=request))
