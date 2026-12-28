"""Authenticate internal service-to-service requests before contacting a model vendor."""
import hmac

from fastapi import Header

from applications.hidata_aiend.src.config import env
from applications.hidata_aiend.src.utils.exception import BusinessException


def service_auth(x_service_secret: str = Header(default="")):
    expected = env.get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
    if not expected or not hmac.compare_digest(expected.encode(), x_service_secret.encode()):
        raise BusinessException("内部服务认证失败", 403)
