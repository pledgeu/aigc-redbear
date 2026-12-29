"""Dispatch a single billable send to the explicitly configured provider."""
from .config import SmsConfig


def send_sms(phone: str, code: str, purpose: str, config: SmsConfig) -> None:
    config.require_ready()
    if config.provider == "aliyun":
        from .aliyun_sms import send_sms as send
    else:
        from .tencent_sms import send_sms as send
    send(phone, code, purpose, config)
