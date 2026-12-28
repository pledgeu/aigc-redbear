from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    channel_reporting_service as report,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

channel_router = APIRouter(prefix="/api/channel", tags=["渠道商推广记录"])


class PointAllocationInput(BaseModel):
    user_id: int = Field(gt=0)
    amount: int = Field(gt=0, le=10_000_000)
    expires_at: datetime | None = None
    validity_days: int | None = Field(default=None, ge=1, le=3650)
    reason: str = Field(default="", max_length=200)


class GroupSettingsInput(BaseModel):
    company_name: str | None = Field(default=None, max_length=100)
    require_approval: bool | None = None
    member_limit: int | None = Field(default=None, ge=1, le=100000)
    admins: list[int] | None = None


class BatchPointAllocationInput(BaseModel):
    items: list[dict[str, int]] = Field(min_length=1, max_length=1000)
    expires_at: datetime | None = None
    validity_days: int | None = Field(default=None, ge=1, le=3650)
    reason: str = Field(default="", max_length=200)


@channel_router.get("/me")
@django_db_connection
def channel_me(user_id: int = Depends(get_current_user_id)):
    return success_response(
        data={
            "companies": [
                report.public_company(c) for c in report.companies_for_user(user_id)
            ],
        }
    )


@channel_router.get("/{code}/members")
@django_db_connection
@consistent_billing_read
def channel_members(
    code: str,
    keyword: str = Query(default="", max_length=100),
    status: str = Query(default="all", pattern="^(all|active|disabled)$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    from ..service.group_service import members
    return success_response(data=members(code, user_id, keyword=keyword, offset=offset, limit=limit, status=status))


@channel_router.get("/{code}/members/{member_id}")
@django_db_connection
@consistent_billing_read
def channel_member_detail(code: str, member_id: int, user_id: int = Depends(get_current_user_id)):
    from ..service.group_service import member_detail
    return success_response(data=member_detail(code, user_id, member_id))


@channel_router.get("/{code}/payments")
@django_db_connection
@consistent_billing_read
def channel_payments(
    code: str,
    month: str = Query(default="", pattern=r"^(|\d{4}-\d{2})$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    report.require_company(user_id, code)
    return success_response(
        data=report.reporting(code, month=month, offset=offset, limit=limit)
    )


@channel_router.get("/{code}/members/{member_id}/consumption")
@django_db_connection
@consistent_billing_read
def channel_member_consumption(
    code: str,
    member_id: int,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    return success_response(data=report.member_consumption(code, user_id, member_id, offset=offset, limit=limit))


@channel_router.get("/{code}/overview")
@django_db_connection
@consistent_billing_read
def channel_overview(code: str, user_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import overview

    return success_response(data=overview(code, user_id))


@channel_router.post("/{code}/members/{member_id}/allocate")
@django_db_connection
def channel_allocate(
    code: str,
    member_id: int,
    body: PointAllocationInput,
    user_id: int = Depends(get_current_user_id),
):
    from datetime import timedelta
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import allocate

    if body.user_id != member_id:
        raise BusinessException("成员参数不一致", status_code=422)
    expires_at = body.expires_at
    if body.validity_days:
        expires_at = timezone.now() + timedelta(days=body.validity_days)
    return success_response(data=allocate(code, user_id, member_id, body.amount, expires_at, body.reason), message="积分分配成功")


@channel_router.post("/{code}/members/{member_id}/approve")
@django_db_connection
def approve_member(code: str, member_id: int, user_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import _company
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import UserProfile
    row = _company(code, user_id)
    profile = UserProfile.objects.filter(user_id=member_id, metadata__referral__channel_code=code).first()
    if profile is None:
        from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
        raise BusinessException("待审核成员不存在", status_code=404)
    metadata = dict(profile.metadata or {})
    referral = dict(metadata.get("referral") or {})
    referral["group_status"] = "active"
    metadata["referral"] = referral
    profile.metadata = metadata
    profile.save(update_fields=["metadata", "updated_at"])
    return success_response({"user_id": member_id, "status": "active"}, "成员已通过审核")


@channel_router.post("/{code}/allocate-batch")
@django_db_connection
def channel_allocate_batch(code: str, body: BatchPointAllocationInput, user_id: int = Depends(get_current_user_id)):
    from datetime import timedelta
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import allocate_batch

    expires_at = body.expires_at or (timezone.now() + timedelta(days=body.validity_days or 365))
    return success_response(data=allocate_batch(code, user_id, body.items, expires_at, body.reason), message="批量积分分配成功")


@channel_router.patch("/{code}/settings")
@django_db_connection
def channel_settings(
    code: str,
    body: GroupSettingsInput,
    user_id: int = Depends(get_current_user_id),
):
    from applications.hidata_backend.hidata_common_backend.src.service.group_service import update_settings

    return success_response(data=update_settings(code, user_id, body.model_dump(exclude_none=True)), message="群组设置已保存")
