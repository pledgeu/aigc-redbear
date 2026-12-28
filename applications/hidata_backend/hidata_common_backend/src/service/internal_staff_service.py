"""Admin-owned storage entitlement, independent of editable profiles and membership."""
from django.db import transaction
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

PREFIX = "internal_staff_storage:"

def is_internal_staff(user_id: int) -> bool:
    return SystemConfig.objects.filter(config_key=f"{PREFIX}{user_id}", status=1, config_value__enabled=True).exists()

def list_internal_staff(keyword: str = "", offset: int = 0, limit: int = 20) -> dict:
    from django.db.models import Q
    ids = [int(key[len(PREFIX):]) for key in SystemConfig.objects.filter(config_key__startswith=PREFIX, status=1, config_value__enabled=True).values_list("config_key", flat=True) if key[len(PREFIX):].isdigit()]
    users = User.objects.filter(id__in=ids).exclude(status=3).order_by("account", "id")
    if keyword.strip():
        users = users.filter(Q(account__icontains=keyword.strip()) | Q(username__icontains=keyword.strip()))
    return {"total": users.count(), "items": list(users.values("id", "account", "username", "status")[offset:offset+limit])}

@transaction.atomic
def set_internal_staff(account: str, enabled: bool) -> dict:
    user = User.objects.filter(account=account.strip()).exclude(status=3).first()
    if user is None:
        raise BusinessException(message="账号不存在，请先创建账号", status_code=400)
    SystemConfig.objects.update_or_create(config_key=f"{PREFIX}{user.id}", defaults={"config_value": {"enabled": enabled}, "status": 1, "description": "内部员工无限存储权益"})
    return {"id": user.id, "account": user.account, "enabled": enabled}
