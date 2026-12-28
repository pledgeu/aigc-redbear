from fastapi import APIRouter, Depends, HTTPException

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import (
    CanvasMapper,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_service import (
    CanvasService,
)
from applications.hidata_backend.shared.project_review import (
    REVIEW_PATH,
    ProjectReviewReadRequest,
    require_project_review_service,
)

project_review_router = APIRouter(
    dependencies=[Depends(require_project_review_service)],
)


@project_review_router.post(REVIEW_PATH)
@django_db_connection
def read_projects(request: ProjectReviewReadRequest):
    if request.project_id:
        if not request.project_id.isdecimal():
            raise HTTPException(422, "无效画布编号")
        canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=request.owner_id, canvas_id=int(request.project_id)
        )
        if canvas is None:
            raise HTTPException(404, "画布不存在")
        # Do not call get_canvas_detail: opening a normal editor updates timestamps.
        return {
            "code": 200,
            "success": True,
            "data": {
                "workspace": CanvasService._serialize_detail(canvas).model_dump(
                    mode="json"
                )
            },
        }
    result = CanvasService.list_user_canvases(
        user_id=request.owner_id,
        keyword=request.search,
        offset=request.offset,
        limit=request.limit,
    )
    return {"code": 200, "success": True, "data": result.model_dump(mode="json")}
