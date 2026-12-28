from fastapi import APIRouter, Depends
from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import get_current_user_id
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import success_response
from applications.hidata_backend.hidata_common_backend.src.schema.media_composition_schema import CanvasMergeVideosRequest, CanvasRenderTimelineRequest
from applications.hidata_backend.hidata_common_backend.src.service.video_compose_service import VideoComposeService

media_router = APIRouter(prefix="/api/media", tags=["media-composition"])

@media_router.post("/merge-videos")
@django_db_connection
def merge_videos(payload: CanvasMergeVideosRequest, user_id: int = Depends(get_current_user_id)):
    return success_response(VideoComposeService.merge(user_id, payload.video_urls, payload.ratio, payload.source_node_ids))

@media_router.post("/render-timeline")
@django_db_connection
def render_timeline(payload: CanvasRenderTimelineRequest, user_id: int = Depends(get_current_user_id)):
    return success_response(VideoComposeService.render_timeline(user_id=user_id, **payload.model_dump(mode="json")))
