"""Tencent Cloud SendSms (2021-01-11). Never log credentials, codes or numbers."""
from dataclasses import dataclass
import logging

from applications.hidata_backend.hidata_common_backend.src.config.env import get_env
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmsConfig:
    enabled: bool
    secret_id: str
    secret_key: str
    app_id: str
    sign_name: str
    login_template: str
    register_template: str
    hash_secret: str
    region: str = 'ap-guangzhou'
    ttl: int = 600
    cooldown: int = 60
    daily_limit: int = 1000

    @classmethod
    def load(cls):
        return cls(
            enabled=get_env('SMS_AUTH_ENABLED', 'false').lower() == 'true',
            secret_id=get_env('TENCENT_SMS_SECRET_ID', ''),
            secret_key=get_env('TENCENT_SMS_SECRET_KEY', ''),
            app_id=get_env('TENCENT_SMS_SDK_APP_ID', ''),
            sign_name=get_env('TENCENT_SMS_SIGN_NAME', ''),
            login_template=get_env('TENCENT_SMS_LOGIN_TEMPLATE_ID', ''),
            register_template=get_env('TENCENT_SMS_REGISTER_TEMPLATE_ID', ''),
            hash_secret=get_env('SMS_CODE_HASH_SECRET', ''),
            region=get_env('TENCENT_SMS_REGION', 'ap-guangzhou'),
            daily_limit=max(1, int(get_env('SMS_DAILY_LIMIT', '1000'))),
        )

    @property
    def ready(self):
        return bool(self.enabled and self.secret_id and self.secret_key and self.app_id
                    and self.sign_name and self.login_template and self.register_template
                    and len(self.hash_secret) >= 32)

    def require_ready(self):
        if not self.ready:
            raise BusinessException('短信登录暂未开放，请使用账号登录', 503)


def send_sms(phone: str, code: str, purpose: str, config: SmsConfig) -> None:
    config.require_ready()
    try:
        from tencentcloud.common import credential
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
        from tencentcloud.sms.v20210111 import sms_client, models
        profile = HttpProfile(endpoint='sms.tencentcloudapi.com', reqTimeout=10)
        client = sms_client.SmsClient(
            credential.Credential(config.secret_id, config.secret_key), config.region,
            ClientProfile(httpProfile=profile),
        )
        request = models.SendSmsRequest()
        request.PhoneNumberSet = ['+86' + phone]
        request.SmsSdkAppId = config.app_id
        request.SignName = config.sign_name
        request.TemplateId = config.register_template if purpose == 'register' else config.login_template
        # Current approved templates contain exactly one parameter and say 10 minutes.
        request.TemplateParamSet = [code]
        response = client.SendSms(request)  # Never automatically retry a billable send.
        statuses = response.SendStatusSet or []
        if len(statuses) == 1 and statuses[0].Code == 'Ok':
            logger.info('Tencent SMS accepted request_id=%s', response.RequestId)
            return
        provider_code = statuses[0].Code if statuses else 'EmptySendStatus'
        logger.warning('Tencent SMS rejected code=%s request_id=%s', provider_code, response.RequestId)
    except Exception as exc:
        # SDK exception strings can contain request parameters: only log safe identifiers.
        logger.warning('Tencent SMS call failed type=%s code=%s', type(exc).__name__,
                       exc.get_code() if hasattr(exc, 'get_code') else 'transport_or_sdk_error')
    raise BusinessException('短信服务暂时繁忙，请稍后再试', 503)
