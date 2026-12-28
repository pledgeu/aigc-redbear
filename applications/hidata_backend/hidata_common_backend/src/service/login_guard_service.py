"""Three failures pause authentication; six require an audited administrator reset."""
import hashlib
import math
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.login_guard_model import LoginGuard
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from ..config.settings import settings
from ..utils.redis_util import RedisUtilError, redis_util


def limit_auth_requests(operation: str, client_ip: str | None) -> None:
    """Bound account creation and password hashing across application workers."""
    if (settings.APP_ENV or "").strip().lower() not in {"production", "staging"}:
        return
    limit = {"register": 5, "login": 30}[operation]
    # Only the ASGI peer (normalized by trusted proxies) can supply this address.
    key = guard_key("auth:" + operation, client_ip or "unknown")
    try:
        if redis_util.increment(key, ttl_seconds=60) > limit:
            error = BusinessException("操作过于频繁，请稍后重试", 429)
            error.retry_after = max(1, redis_util.ttl(key))
            raise error
    except RedisUtilError:
        raise BusinessException("账号安全服务暂不可用，请稍后重试", 503) from None


def guard_key(scope, subject):
    return scope + ":" + hashlib.sha256(str(subject).encode()).hexdigest()


def blocked_error(row, now):
    if row.locked:
        return BusinessException("登录已封锁，请联系管理员解锁", status_code=403, code=40310)
    if row.cooldown_until and row.cooldown_until > now:
        minutes = max(1, math.ceil((row.cooldown_until - now).total_seconds() / 60))
        error = BusinessException(f"密码错误次数过多，请在 {minutes} 分钟后重试", status_code=429, code=42910)
        error.retry_after = max(1, math.ceil((row.cooldown_until - now).total_seconds()))
        return error
    return None


def check_login_allowed(user_id):
    row = LoginGuard.objects.filter(key=guard_key("password", user_id)).first()
    error = blocked_error(row, timezone.now()) if row else None
    if error:
        raise error


def _attempt(scope, subject, verify):
    # Hold the row lock across verification so parallel attempts cannot bypass a limit.
    # Return errors, then raise AFTER commit: failed-login state must not roll back.
    with transaction.atomic():
        key = guard_key(scope, subject)
        LoginGuard.objects.get_or_create(key=key)
        row = LoginGuard.objects.select_for_update().get(key=key)
        now = timezone.now()
        error = blocked_error(row, now)
        if error:
            return error
        if verify():
            row.failures = 0
            row.cooldown_until = None
            row.save(update_fields=["failures", "cooldown_until"])
            return None
        row.failures += 1
        if row.failures >= 6:
            row.locked = True
        elif row.failures == 3:
            row.cooldown_until = timezone.now() + timedelta(minutes=10)
        row.save(update_fields=["failures", "cooldown_until", "locked"])
        return blocked_error(row, timezone.now()) or BusinessException("账号或密码错误", status_code=401)


def authenticate(scope, subject, verify):
    error = _attempt(scope, subject, verify)
    if error:
        raise error


def unlock_user(user):
    # Caller owns the transaction containing the audit record. Keep rows to serialize
    # concurrent attempts and resets against the same lock.
    keys = sorted([guard_key("password", user.id), guard_key("gateway", user.account), guard_key("secondary", user.account)])
    for key in keys:
        LoginGuard.objects.get_or_create(key=key)
        row = LoginGuard.objects.select_for_update().get(key=key)
        row.failures = 0
        row.cooldown_until = None
        row.locked = False
        row.save(update_fields=["failures", "cooldown_until", "locked"])
