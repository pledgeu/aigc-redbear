"""SMS credentials belong only to the common backend, independently of storage."""
from dataclasses import dataclass, replace
import re

from ...config.settings import _get_config
from ...utils.exception import BusinessException


def _value(name, default=""):
    value = _get_config(name)
    return default if value is None else value.strip()


def _number(name, default):
    try:
        return int(_value(name, str(default)))
    except ValueError:
        return 0  # An invalid deployment setting must not prevent password login.


@dataclass(frozen=True, repr=False)
class SmsConfig:
    enabled: bool
    secret_id: str
    secret_key: str
    app_id: str
    sign_name: str
    login_template: str
    register_template: str
    hash_secret: str
    region: str = "ap-guangzhou"
    ttl: int = 600
    cooldown: int = 60
    daily_limit: int = 1000
    provider: str = "tencent"
    code_variable: str = "code"

    @classmethod
    def load(cls):
        provider = _value("SMS_PROVIDER").lower()
        if provider == "aliyun":
            template = _value("ALIYUN_SMS_LOGIN_TEMPLATE_CODE")
            credentials = dict(
                secret_id=_value("ALIYUN_SMS_ACCESS_KEY_ID"),
                secret_key=_value("ALIYUN_SMS_ACCESS_KEY_SECRET"),
                app_id="", sign_name=_value("ALIYUN_SMS_SIGN_NAME"),
                login_template=template, register_template=template,
                code_variable=_value("ALIYUN_SMS_CODE_VARIABLE", "code"),
            )
        elif provider == "tencent":
            template = _value("TENCENT_SMS_LOGIN_TEMPLATE_ID")
            credentials = dict(
                secret_id=_value("TENCENT_SMS_SECRET_ID"),
                secret_key=_value("TENCENT_SMS_SECRET_KEY"),
                app_id=_value("TENCENT_SMS_SDK_APP_ID"), sign_name=_value("TENCENT_SMS_SIGN_NAME"),
                login_template=template, register_template=_value("TENCENT_SMS_REGISTER_TEMPLATE_ID") or template,
                region=_value("TENCENT_SMS_REGION", "ap-guangzhou"),
            )
        else:
            credentials = dict(
                secret_id="", secret_key="", app_id="", sign_name="", login_template="", register_template="",
            )
        config = cls(
            enabled=_value("SMS_AUTH_ENABLED").lower() in {"1", "true", "yes", "on"},
            provider=provider, hash_secret=_value("SMS_CODE_HASH_SECRET"),
            ttl=_number("SMS_CODE_TTL_SECONDS", 600), daily_limit=_number("SMS_DAILY_LIMIT", 1000),
            **credentials,
        )
        # The same switch controls phone aliases, the public config and OTP issuance.
        return config if config.ready else replace(config, enabled=False)

    @property
    def ready(self):
        if not (self.enabled and self.secret_id and self.secret_key and self.sign_name
                and self.login_template and self.register_template and len(self.hash_secret) >= 32
                and 60 <= self.ttl <= 600 and self.daily_limit > 0):
            return False
        if self.provider == "aliyun":
            return bool(re.fullmatch(r"SMS_[0-9]+", self.login_template)
                        and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", self.code_variable))
        return bool(self.provider == "tencent" and self.app_id and self.region)

    def require_ready(self):
        if not self.ready:
            raise BusinessException("短信登录暂未开放，请使用账号登录", 503)
