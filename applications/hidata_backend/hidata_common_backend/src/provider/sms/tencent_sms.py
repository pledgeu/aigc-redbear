"""Tencent Cloud SendSms (2021-01-11). Never log credentials, codes or numbers."""
import logging

from .config import SmsConfig
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

logger = logging.getLogger(__name__)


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
        # The login template must accept one parameter, the OTP.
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
