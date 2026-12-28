from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..service.personal_referral_service import invitation_summary, inviter_for_code
from ..service.referral_coupon_service import available_coupons, coupon_center
from ..utils.jwt_util import get_current_user_id

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
    find_company,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

referral_router = APIRouter(prefix="/api/referral", tags=["注册推广"])


class BindReferralInput(BaseModel):
    referral_code: str = Field(
        min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )


@referral_router.get("/personal/coupons")
@django_db_connection
def personal_coupons(
    status: str = Query(default="available", pattern="^(available|used|expired|all)$"),
    user_id: int = Depends(get_current_user_id),
):
    if status == "available":
        # Keep the original reservation semantics for checkout clients.
        return success_response(data={"items": available_coupons(user_id)})
    return success_response(data={"items": coupon_center(user_id, status)})


@referral_router.get("/personal/summary")
@django_db_connection
def personal_summary(user_id: int = Depends(get_current_user_id)):
    return success_response(data=invitation_summary(user_id))


@referral_router.get("/me")
@django_db_connection
def personal_referral(user_id: int = Depends(get_current_user_id)):
    """Return attribution; unassigned accounts may bind once via /bind."""
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
        UserProfile,
    )

    profile = UserProfile.objects.filter(user_id=user_id).first()
    referral = (profile.metadata or {}).get("referral", {}) if profile else {}
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import PersonalInvitation
    from applications.hidata_backend.hidata_common_backend.src.service.personal_referral_service import new_code
    personal, _ = PersonalInvitation.objects.get_or_create(user_id=user_id, defaults={"code": new_code()})
    if personal and personal.inviter_id and not referral:
        source_code = PersonalInvitation.objects.filter(user_id=personal.inviter_id).values_list("code", flat=True).first()
        referral = {**referral, "code": source_code or "", "inviter_id": personal.inviter_id, "channel_name": personal.inviter.username or personal.inviter.account if personal.inviter else "好友邀请"}
    return success_response(
        data={
            "bound": bool(referral),
            "code": referral.get("channel_code") or referral.get("code") or "",
            "personal_code": personal.code if personal else "",
            "kind": referral.get("sales_channel") or (
                "personal" if referral.get("inviter_id") else ""
            ),
            "company_name": "",
            "inviter_id": referral.get("inviter_id"),
            "bound_at": referral.get("bound_at"),
            "editable": not bool(referral),
        }
    )


@referral_router.post("/bind")
@django_db_connection
def bind_referral(
    body: BindReferralInput, user_id: int = Depends(get_current_user_id)
):
    from django.db import transaction
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
        PersonalInvitation,
        UserProfile,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
        bind_registration,
    )

    code = body.referral_code.strip().upper()
    with transaction.atomic():
        profile = UserProfile.objects.select_for_update().filter(user_id=user_id).first()
        if profile is None:
            raise BusinessException("账号资料不存在", status_code=404)
        if (profile.metadata or {}).get("referral"):
            raise BusinessException("邀请码已绑定，不能重复修改", status_code=409)
        personal = PersonalInvitation.objects.select_for_update().filter(user_id=user_id).first()
        if personal and personal.inviter_id:
            raise BusinessException("邀请码已绑定，不能重复修改", status_code=409)
        bind_registration(profile, code)
    return success_response({"code": code, "bound": True}, "邀请码绑定成功")


@referral_router.get("/{code}")
@django_db_connection
def public_referral(code: str):
    if len(code) > 64 or not all(
        c.isascii() and (c.isalnum() or c in "_-") for c in code
    ):
        raise BusinessException("邀请码格式不正确，请检查或留空", status_code=422)
    if code.upper().startswith("P-"):
        inviter_for_code(code)
        return success_response(data={"code": code.upper(), "kind": "personal", "company_name": "好友邀请"})
    company = find_company(code)
    if not company:
        raise BusinessException("邀请码不存在或已停用，请检查或留空", status_code=404)
    return success_response(
        data={"code": code.strip().upper(), "company_name": "邀请方"}
    )
