from fastapi import APIRouter, Depends

from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import success_response
from applications.hidata_backend.hidata_common_backend.src.service.media_name_service import MediaNameRequest, rename_media
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import get_current_user_id

media_name_router = APIRouter(prefix="/api/assets/media", tags=["素材名称"])


@media_name_router.patch("/name")
@django_db_connection
def update_media_name(body: MediaNameRequest, user_id: int = Depends(get_current_user_id)):
    return success_response(rename_media(user_id, body))
