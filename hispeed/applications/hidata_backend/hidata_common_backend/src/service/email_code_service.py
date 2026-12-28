"""Single-use HiSpeed signup codes. No addresses or plaintext codes in Redis."""
import hashlib
import hmac
import secrets

from django.conf import settings as mail_settings
from django.core.mail import send_mail
from redis.exceptions import RedisError

from ..config.env import get_env
from ..config.settings import settings
from ..utils.exception import BusinessException
from ..utils.redis_util import redis_util
from .open_console_access import self_service_enabled
from .sms_code_service import RESERVE, VERIFY, VERIFY_LIMIT


def email_auth_enabled() -> bool:
    return (get_env("HISPEED_EMAIL_AUTH_ENABLED") or "").strip().lower() in {"true", "1", "on", "yes"}


def _daily_limit() -> int:
    try:
        return int(get_env("HISPEED_EMAIL_DAILY_LIMIT") or "1000")
    except (TypeError, ValueError):
        return 0


def email_registration_ready() -> bool:
    return bool(
        self_service_enabled() and email_auth_enabled() and settings.AUTH_SESSIONS_ENABLED
        and len((get_env("HISPEED_EMAIL_CODE_HASH_SECRET") or "").encode()) >= 32
        and mail_settings.EMAIL_HOST and mail_settings.DEFAULT_FROM_EMAIL
        and mail_settings.EMAIL_HOST_USER and mail_settings.EMAIL_HOST_PASSWORD
        and 0 < mail_settings.EMAIL_PORT <= 65535
        and bool(mail_settings.EMAIL_USE_SSL) != bool(mail_settings.EMAIL_USE_TLS)
        and _daily_limit() > 0
    )


def _send_code(email: str, code: str) -> None:
    try:
        delivered = send_mail(
            "HiSpeed 注册验证码",
            f"你的 HiSpeed 注册验证码是 {code}，10 分钟内有效。\n"
            "请勿向任何人提供此验证码。如果你没有申请注册，请忽略本邮件。",
            mail_settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False,
        )
    except Exception:
        # SMTP diagnostics can contain message bodies and recipient addresses.
        delivered = 0
    if delivered != 1:
        raise BusinessException("验证码邮件发送失败，请稍后重试", 503)


class EmailCodeService:
    cooldown = 60
    ttl = 600

    def __init__(self):
        if not email_registration_ready():
            raise BusinessException("邮箱注册暂时不可用", 503)
        self._secret = (get_env("HISPEED_EMAIL_CODE_HASH_SECRET") or "").encode()
        self._prefix = redis_util.namespaced_key("auth:email:register:v1") + ":"
        self._redis = redis_util.client

    def _digest(self, kind, value):
        return hmac.new(self._secret, f"register:{kind}:{value}".encode(), hashlib.sha256).hexdigest()

    def send(self, email: str, ip: str):
        target = self._digest("email", email)
        keys = [
            self._prefix + "cooldown:" + target,
            self._prefix + "daily:" + target,
            self._prefix + "ip:" + self._digest("ip", ip),
            self._prefix + "global:daily",
        ]
        try:
            # Reserve all quotas together before SMTP. Uncertain sends retain their limits.
            if self._redis.eval(RESERVE, 4, *keys, self.cooldown, 5, 20, _daily_limit()):
                error = BusinessException("验证码发送较频繁，请稍后再试", 429)
                error.retry_after = self.cooldown
                raise error
            code = f"{secrets.randbelow(1_000_000):06d}"
            _send_code(email, code)
            key = self._prefix + "code:" + target
            with self._redis.pipeline(transaction=True) as pipeline:
                pipeline.delete(key)
                pipeline.hset(key, mapping={"digest": self._digest("code", f"{email}:{code}"), "attempts": 0})
                pipeline.expire(key, self.ttl)
                pipeline.execute()
        except RedisError:
            raise BusinessException("邮箱验证暂时不可用，请稍后重试", 503) from None
        return {"expires_in": self.ttl, "retry_after": self.cooldown}

    def consume(self, email: str, code: str, ip: str):
        try:
            attempts = self._redis.eval(VERIFY_LIMIT, 1, self._prefix + "verify-ip:" + self._digest("ip", ip))
            if attempts > 60:
                raise BusinessException("验证尝试较频繁，请稍后再试", 429)
            key = self._prefix + "code:" + self._digest("email", email)
            # One atomic compare/consume across workers. Five failures invalidate this code.
            accepted = self._redis.eval(VERIFY, 1, key, self._digest("code", f"{email}:{code}"))
        except RedisError:
            raise BusinessException("邮箱验证暂时不可用，请稍后重试", 503) from None
        if not accepted:
            raise BusinessException("邮箱验证码不正确或已失效，请重新获取", 400)
