from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import BigIntegerField, BooleanField, CharField, Count, JSONField, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import AuthSessionService

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
    PhoneIdentity,
    PersonalInvitation,
)
from applications.hidata_backend.hidata_common_backend.src.utils.encryption_util import (
    generate_password_hash,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.utils.security import AdminIdentity

from applications.hidata_backend.hidata_manage_backend.src.service.billing_service import (
    BillingManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.common_service import (
    AdminCommonService,
)


from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask


class UserManageService:
    @staticmethod
    def serialize_user(
        user: User,
        points_balance: int = 0,
        email: str | None = None,
    ) -> dict[str, Any]:
        if email is None:
            profile = getattr(user, "profile", None)
            email = profile.email if profile is not None else ""
        metadata = getattr(user, "admin_metadata", None) or {}
        referral = metadata.get("referral") or {}
        inviter_id = getattr(user, "admin_inviter_id", None)
        registered = getattr(user, "admin_invited_at_registration", False)
        source = "company" if referral.get("channel_code") else "personal" if inviter_id and registered else "unrecorded"
        return {
            "registration_source": source,
            "referral_company": referral.get("channel_name", ""),
            "referral_code": referral.get("channel_code", "") if source == "company" else (getattr(user, "admin_inviter_code", "") or "") if source == "personal" else "",
            "referral_recipient_user_id": referral.get("recipient_user_id") if source == "company" else inviter_id if source == "personal" else None,
            "referral_bound_at": referral.get("bound_at", ""),
            "id": user.id,
            "account": user.account,
            "username": user.username or "",
            "email": email or "",
            "phone": getattr(user, "admin_phone", "") or "",
            "role": user.role,
            "points_balance": points_balance,
            "disabled": int(user.status or 1) != 1,
            "created_at": AdminCommonService.format_time(user.created_at),
            "last_login_at": AdminCommonService.format_time(user.last_login_at),
            "last_login_ip": getattr(user, "last_login_ip", None) or "",
        }


    @staticmethod
    def users_with_admin_fields(queryset):
        profile = UserProfile.objects.filter(user_id=OuterRef("id"))
        phone_identity = PhoneIdentity.objects.filter(user_id=OuterRef("id"))
        point_account = UserPointAccount.objects.filter(user_id=OuterRef("id"))
        invitation = PersonalInvitation.objects.filter(user_id=OuterRef("id"))
        inviter = PersonalInvitation.objects.filter(user_id=OuterRef("inviter_id"))
        return queryset.annotate(
            admin_metadata=Subquery(profile.values("metadata")[:1], output_field=JSONField()),
            admin_inviter_id=Subquery(invitation.values("inviter_id")[:1]),
            admin_invited_at_registration=Subquery(invitation.values("registration_attribution")[:1], output_field=BooleanField()),
            admin_inviter_code=Subquery(invitation.annotate(inviter_code=Subquery(inviter.values("code")[:1])).values("inviter_code")[:1], output_field=CharField()),
            admin_email=Coalesce(
                Subquery(profile.values("email")[:1], output_field=CharField()),
                Value(""),
                output_field=CharField(),
            ),
            admin_phone=Coalesce(
                Subquery(phone_identity.values("phone")[:1], output_field=CharField()),
                Subquery(profile.values("phone")[:1], output_field=CharField()),
                Value(""),
                output_field=CharField(),
            ),
            admin_company=Coalesce(
                Subquery(profile.values("company")[:1], output_field=CharField()),
                Value(""),
                output_field=CharField(),
            ),
            admin_points_balance=Coalesce(
                Subquery(point_account.values("balance")[:1], output_field=BigIntegerField()),
                Value(0),
                output_field=BigIntegerField(),
            ),
            admin_frozen_points=Coalesce(
                Subquery(point_account.values("frozen_balance")[:1], output_field=BigIntegerField()),
                Value(0),
                output_field=BigIntegerField(),
            ),
        )


    @staticmethod
    def list_users(
        offset: int = 0,
        limit: int = 20,
        keyword: str = "",
    ) -> dict[str, Any]:
        qs = User.objects.exclude(status=3).order_by("-created_at", "-id")
        kw = (keyword or "").strip()
        if kw:
            profile_user_ids = UserProfile.objects.filter(
                Q(email__icontains=kw) | Q(phone__icontains=kw)
                | Q(metadata__referral__channel_name__icontains=kw)
                | Q(metadata__referral__channel_code__icontains=kw),
            ).values_list("user_id", flat=True)
            phone_user_ids = PhoneIdentity.objects.filter(
                phone__icontains=kw,
            ).values_list("user_id", flat=True)
            qs = qs.filter(
                Q(account__icontains=kw)
                | Q(username__icontains=kw)
                | Q(id__in=profile_user_ids)
                | Q(id__in=phone_user_ids)
            )
        total = qs.count()
        users = list(UserManageService.users_with_admin_fields(qs)[offset: offset + limit])
        items = [
            UserManageService.serialize_user(
                user,
                int(user.admin_points_balance or 0),
                user.admin_email or "",
            )
            for user in users
        ]
        return {"items": items, "total": total}


    @staticmethod
    def get_user_detail(user_id: int) -> dict[str, Any]:
        user = UserManageService.users_with_admin_fields(
            User.objects.exclude(status=3),
        ).filter(id=user_id).first()
        if user is None:
            raise BusinessException("用户不存在", status_code=404)
        result = UserManageService.serialize_user(
            user,
            int(user.admin_points_balance or 0),
            user.admin_email or "",
        )
        recharge_summary = PointTransaction.objects.filter(
            user_id=user.id,
            transaction_type="order_grant",
            change_amount__gt=0,
            related_type="order",
            related_id__in=Order.objects.filter(
                user_id=user.id,
                order_type="point_recharge",
            ).values("id"),
        ).aggregate(
            points=Sum("change_amount"),
            count=Count("id"),
        )
        consumption_summary = GenerateTask.objects.filter(
            user_id=user.id,
            status="success",
        ).exclude(task_type="workflow_snapshot").aggregate(
            points=Sum("cost_point"),
            count=Count("id"),
        )
        result.update({
            "phone": user.admin_phone or "",
            "company": user.admin_company or "",
            "frozen_points": int(user.admin_frozen_points or 0),
            "total_recharged_points": int(recharge_summary["points"] or 0),
            "recharge_transaction_count": int(recharge_summary["count"] or 0),
            "total_consumed_points": int(consumption_summary["points"] or 0),
            "consumed_task_count": int(consumption_summary["count"] or 0),
            "recent_transactions": [
                BillingManageService.serialize_point_txn(txn)
                for txn in PointTransaction.objects.filter(user_id=user.id).order_by("-created_at")[:8]
            ],
        })
        return result


    @staticmethod
    def consumption_tasks(
        user_id: int | None = None,
        *,
        start_date: date,
        end_date: date,
        mode: str = "consumption",
    ):
        if start_date > end_date or end_date == date.max:
            raise BusinessException("请选择有效的日期范围，开始日期不能晚于结束日期", status_code=400)
        if user_id is not None and not User.objects.exclude(status=3).filter(id=user_id).exists():
            raise BusinessException("用户不存在", status_code=404)

        # Match the lifetime consumption metric: successful task settlements,
        # never freezes, refunds, or administrative balance adjustments.
        # An exclusive next-day boundary includes all of the selected end date.
        start = datetime.combine(start_date, time.min, tzinfo=AdminCommonService.SHANGHAI)
        end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=AdminCommonService.SHANGHAI)
        scope = {"user_id": user_id} if user_id is not None else {}
        if mode == "usage":
            scope.update(submitted_at__gte=start, submitted_at__lt=end)
        elif mode == "consumption":
            scope.update(status="success", finished_at__gte=start, finished_at__lt=end)
        else:
            raise BusinessException("不支持的统计口径", status_code=400)
        return GenerateTask.objects.filter(**scope).exclude(task_type="workflow_snapshot")

    @staticmethod
    def get_user_consumption(
        user_id: int | None = None,
        *,
        start_date: date,
        end_date: date,
        offset: int = 0,
        limit: int = 20,
        mode: str = "consumption",
    ) -> dict[str, Any]:
        options = {"mode": mode} if mode != "consumption" else {}
        tasks = UserManageService.consumption_tasks(user_id, start_date=start_date, end_date=end_date, **options)
        summary = tasks.aggregate(points=Sum("cost_point", filter=Q(status="success")), count=Count("id"))
        order_field = "-submitted_at" if mode == "usage" else "-finished_at"
        return {
            **({"report_mode": "usage"} if mode == "usage" else {}),
            "total": int(summary["count"] or 0),
            "summary": {"total_consumed_points": int(summary["points"] or 0)},
            "items": [
                {
                    "id": task.id,
                    "user_id": task.user_id,
                    "account": task.user.account,
                    "username": task.user.username or "",
                    "task_no": task.task_id,
                    "title": task.title or "",
                    "task_type": task.task_type,
                    "model": task.model.name if task.model else "",
                    "params": getattr(task, "params", {}) or {},
                    "prompt": getattr(task, "prompt", "") or "",
                    "status": getattr(task, "status", "success"),
                    "submitted_at": AdminCommonService.format_time(getattr(task, "submitted_at", None)),
                    "cost_point": int(task.cost_point or 0) if getattr(task, "status", "success") == "success" else 0,
                    "finished_at": AdminCommonService.format_time(task.finished_at),
                }
                for task in tasks.select_related("model", "user").order_by(order_field, "-id")[offset: offset + limit]
            ],
        }

    @staticmethod
    @transaction.atomic
    def reset_user_password(user_id: int, new_password: str) -> dict[str, Any]:
        user = UserMapper.get_user_by_id(user_id)
        if user is None:
            raise BusinessException("用户不存在", status_code=404)
        if len(new_password or "") < 8:
            raise BusinessException("密码长度不能少于 8 位", status_code=400)
        user.password_hash = generate_password_hash(new_password)
        user.save(update_fields=["password_hash", "updated_at"])
        AuthSessionService.revoke_all(user_id=user.id, reason="admin_password_reset")
        return {"id": user.id}

    @staticmethod
    @transaction.atomic
    def toggle_user(user_id: int) -> bool:
        user = UserMapper.get_user_by_id(user_id)
        if user is None:
            raise BusinessException("用户不存在", status_code=404)
        new_status = 1 if int(user.status or 1) == 2 else 2
        User.objects.filter(id=user.id).update(status=new_status)
        return new_status == 1

    @staticmethod
    @transaction.atomic
    def invite_user(
        *,
        account: str,
        temporary_password: str,
        username: str | None,
        email: str | None,
        role: str,
        initial_points: int,
        admin: AdminIdentity,
    ) -> dict[str, Any]:
        if UserMapper.get_user_by_account(account) is not None:
            raise BusinessException("账号已存在", status_code=409)
        if len(temporary_password or "") < 8:
            raise BusinessException("密码长度不能少于 8 位", status_code=400)
        password_hash = generate_password_hash(temporary_password)
        user = User(
            account=account,
            password_hash=password_hash,
            username=username or account[:50],
            role=role,
        )
        try:
            with transaction.atomic():
                user = UserMapper.create_user(user)
        except IntegrityError:
            if UserMapper.get_user_by_account(account) is not None:
                raise BusinessException("账号已存在", status_code=409) from None
            raise
        profile = UserProfile(user=user, email=email or "")
        UserMapper.create_user_profile(profile)
        pa = UserPointAccount(user=user, balance=initial_points, frozen_balance=0)
        BillingMapper.create_point_account(pa)
        if initial_points:
            txn_no = f"ADMP{user.id}{timezone.now().strftime('%Y%m%d%H%M%S')}"
            PointTransaction(
                user=user,
                transaction_no=txn_no,
                transaction_type="admin_grant",
                change_amount=initial_points,
                balance_after=initial_points,
                related_type="admin_invite",
                related_id=None,
                description=f"管理员邀请赠送 {initial_points} 积分",
                metadata={"operator": {"id": admin.user_id, "account": admin.account, "username": admin.username}},
            ).save()
        return UserManageService.serialize_user(user, initial_points)

    # ================= 系统配置 =================
