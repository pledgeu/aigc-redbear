"""Account storage: pending uploads reserve bytes, deleted files release them."""

from django.db import transaction
from django.db.models import Q, Sum

from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
    membership_for_user,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

from applications.hidata_backend.hidata_common_backend.src.service.internal_staff_service import is_internal_staff
from .storage_capacity import account_capacity

GIB = 1024 ** 3


def storage_usage(user_id: int) -> dict:
    membership = membership_for_user(user_id)
    limit_gb = membership["storage_limit_gb"]
    capacity = account_capacity(user_id)
    if capacity is None:
        used = File.objects.filter(user_id=user_id, status__in=[0, 1]).aggregate(
            total=Sum("file_size", filter=Q(file_size__gt=0))
        )["total"] or 0
    else:
        used, allocation = capacity
        limit_gb = max(limit_gb, allocation)
    unlimited = is_internal_staff(user_id)
    limit = None if unlimited else limit_gb * GIB
    return {
        "used_bytes": used,
        "limit_bytes": limit,
        "remaining_bytes": None if limit is None else max(0, limit - used),
        "limit_gb": None if unlimited else limit_gb,
        "is_unlimited": unlimited,
        "membership_tier": membership["tier"],
        "membership_label": membership["label"] if membership["tier"] != "none" else "免费用户",
        "membership_expires_at": membership.get("expires_at"),
        "is_full": False if limit is None else used >= limit,
    }


def lock_storage_owner(user_id: int) -> None:
    """Call inside atomic; a shared owner lock serializes all byte reservations."""
    user = User.objects.select_for_update(no_key=True).filter(id=user_id).first()
    if user is None or user.status != 1:
        raise BusinessException(message="用户不存在或账号已停用", status_code=403)


def ensure_storage_available(user_id: int, incoming_bytes: int) -> None:
    if type(incoming_bytes) is not int or incoming_bytes < 0:
        raise BusinessException(message="无法确认文件大小，请重新上传", status_code=400)
    usage = storage_usage(user_id)
    if usage["is_unlimited"]:
        return
    if usage["is_full"] or incoming_bytes > usage["remaining_bytes"]:
        raise BusinessException(
            message=f"云存储空间不足（当前额度 {usage['limit_gb']}GB），请升级会员或清理文件后重试",
            status_code=403,
        )


def save_new_file(file_record: File) -> File:
    if not file_record.user_id:
        file_record.save()
        return file_record
    with transaction.atomic():
        lock_storage_owner(file_record.user_id)
        ensure_storage_available(file_record.user_id, file_record.file_size)
        file_record.save()
    return file_record
