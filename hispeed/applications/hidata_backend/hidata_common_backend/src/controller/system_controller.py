from fastapi import APIRouter

from ..config.django_config import django_db_connection
from ..schema.common_schema import success_response
from ..service.contact_service import public_group_qr

contact_router = APIRouter(prefix="/api/contact", tags=["hidata_common_backend模块"])


@contact_router.get("/wechat-group")
@django_db_connection
def wechat_group():
    return success_response(data={"image": public_group_qr()})
