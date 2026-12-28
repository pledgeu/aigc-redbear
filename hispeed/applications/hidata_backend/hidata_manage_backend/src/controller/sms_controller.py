from fastapi import APIRouter, Query
from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import ADMIN_REQUIRED
from applications.hidata_backend.hidata_manage_backend.src.schema import success_response
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity
from applications.hidata_backend.hidata_manage_backend.src.service.sms_statistics_service import TencentSmsStatisticsService

router = APIRouter(prefix="/api/admin/sms", tags=["admin-sms"])

@router.get("/overview")
@django_db_connection
def sms_overview(refresh: bool = Query(default=False), _admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(TencentSmsStatisticsService.snapshot(refresh=refresh), "腾讯云短信统计读取成功")
