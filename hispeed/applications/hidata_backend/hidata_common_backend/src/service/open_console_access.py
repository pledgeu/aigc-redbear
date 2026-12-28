"""Console rollout eligibility; customer Bearer APIs remain independently usable."""
from ..config.env import get_env
from ..model.users_model import User
from ..utils.exception import BusinessException


def self_service_enabled() -> bool:
    """Only a standalone '*' opts into automatic provisioning for all active users."""
    return (get_env("HISPEED_CONSOLE_ACCOUNTS") or "").strip() == "*"


def require_console_access(user_id):
    configured = get_env('HISPEED_CONSOLE_ACCOUNTS')
    if configured is None and get_env('APP_ENV', 'development') == 'development':
        return
    active = User.objects.filter(pk=user_id, status=1)
    if not self_service_enabled():
        accounts = {value.strip() for value in (configured or '').split(',') if value.strip()}
        active = active.filter(account__in=accounts)
    if not active.exists():
        raise BusinessException('HiSpeed 控制台暂未向此账号开放', 403)
