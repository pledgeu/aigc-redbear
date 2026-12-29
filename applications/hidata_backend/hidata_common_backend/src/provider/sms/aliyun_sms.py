"""Alibaba Cloud domestic SendSms with a single OTP variable."""
import json
import logging

from .config import SmsConfig
from ...utils.exception import BusinessException

logger = logging.getLogger(__name__)


def send_sms(phone: str, code: str, purpose: str, config: SmsConfig) -> None:
    config.require_ready()
    try:
        from alibabacloud_dysmsapi20170525.client import Client
        from alibabacloud_dysmsapi20170525.models import SendSmsRequest
        from alibabacloud_tea_openapi.utils_models import Config
        from darabonba.runtime import RuntimeOptions

        client = Client(Config(
            access_key_id=config.secret_id, access_key_secret=config.secret_key,
            endpoint="dysmsapi.aliyuncs.com", protocol="HTTPS",
        ))
        request = SendSmsRequest(
            phone_numbers=phone, sign_name=config.sign_name,
            template_code=config.register_template if purpose == "register" else config.login_template,
            template_param=json.dumps({config.code_variable: code}, separators=(",", ":")),
        )
        result = client.send_sms_with_options(request, RuntimeOptions(
            connect_timeout=3000, read_timeout=8000, autoretry=False, max_attempts=1,
        ))
        if result.status_code == 200 and result.body and result.body.code == "OK":
            return
        logger.warning("Aliyun SMS request rejected")
    except Exception as exc:
        # Provider error messages and request URLs may include the phone and OTP.
        logger.warning("Aliyun SMS request failed type=%s", type(exc).__name__)
    raise BusinessException("短信服务暂时繁忙，请稍后再试", 503)
