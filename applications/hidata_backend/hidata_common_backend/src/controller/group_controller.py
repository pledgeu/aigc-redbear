"""First-class group aliases for clients that do not use the legacy channel name."""

from datetime import timedelta

from django.utils import timezone
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import success_response
from applications.hidata_backend.hidata_common_backend.src.service import channel_reporting_service as report
from applications.hidata_backend.hidata_common_backend.src.service.group_service import overview, members
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import get_current_user_id

router = APIRouter(prefix="/api/group", tags=["群组管理"])


class AllocationInput(BaseModel):
    user_id: int = Field(gt=0)
    amount: int = Field(gt=0)
    validity_days: int = Field(default=365, ge=1, le=3650)
    reason: str = Field(default="", max_length=200)


@router.get("/me")
@django_db_connection
def my_groups(user_id: int = Depends(get_current_user_id)):
    return success_response({"items": [overview(row.config_value["code"], user_id) for row in report.companies_for_user(user_id)]})


@router.get("/{code}/overview")
@django_db_connection
def group_overview(code: str, user_id: int = Depends(get_current_user_id)):
    return success_response(overview(code, user_id))


@router.get("/{code}/members")
@django_db_connection
def group_members(code: str, keyword: str = Query(default="", max_length=100), offset: int = Query(default=0, ge=0), limit: int = Query(default=30, ge=1, le=100), user_id: int = Depends(get_current_user_id)):
    return success_response(members(code, user_id, keyword, offset, limit))


@router.post("/{code}/allocate")
@django_db_connection
def group_allocate(code: str, body: AllocationInput, owner_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import allocate
    return success_response(allocate(code, owner_id, body.user_id, body.amount, timezone.now() + timedelta(days=body.validity_days), body.reason), "积分分配成功")
