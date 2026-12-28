"""Official SDK signing with a single attempt for each paid submission."""
import hashlib
import json
import re

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_request_context import provider_request_headers


def sub_app_id() -> int:
    value = (get_env("TENCENT_VOD_SUB_APP_ID") or "").strip()
    if not value.isdecimal() or int(value) <= 0:
        raise BusinessException("请配置TENCENT_VOD_SUB_APP_ID为云点播应用ID", 424)
    return int(value)


def session_fields() -> dict:
    headers = provider_request_headers()
    key = headers.get("Idempotency-Key") or headers.get("X-Platform-Task-No")
    # VOD accepts at most 50 characters; keep platform identifiers out of logs.
    return {"SessionId": "hidata-" + hashlib.sha256(key.encode()).hexdigest()[:40]} if key else {}


class VodClient:
    def _sdk_client(self):
        from tencentcloud.common.credential import Credential
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
        from tencentcloud.common.retry import NoopRetryer
        from tencentcloud.vod.v20180717.vod_client import VodClient as SDKClient

        secret_id = (get_env("TENCENTCLOUD_SECRET_ID") or "").strip()
        secret_key = (get_env("TENCENTCLOUD_SECRET_KEY") or "").strip()
        if not secret_id or not secret_key:
            raise BusinessException("请配置腾讯云CAM的TENCENTCLOUD_SECRET_ID和TENCENTCLOUD_SECRET_KEY", 424)
        token = (get_env("TENCENTCLOUD_TOKEN") or "").strip() or None
        profile = ClientProfile(
            httpProfile=HttpProfile(endpoint="vod.tencentcloudapi.com", reqTimeout=60),
            retryer=NoopRetryer(), disable_region_breaker=True,
        )
        return SDKClient(Credential(secret_id, secret_key, token), "", profile)

    def call(self, action: str, params: dict) -> dict:
        from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

        try:
            # The generic SDK call preserves newly introduced WAND fields.
            raw = self._sdk_client().call(action, params)
        except TencentCloudSDKException as exc:
            code = str(exc.get_code() or "")
            safe_code = code if re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", code) else "SDK_ERROR"
            message = "腾讯VOD调用异常，请查询原任务，勿重复提交"
            if code.startswith(("AuthFailure", "UnauthorizedOperation")):
                message = "腾讯VOD鉴权失败或CAM账号未获云点播权限"
            elif code.startswith(("InvalidParameter", "MissingParameter")):
                message = "腾讯VOD请求参数不符合模型要求"
            elif code.startswith(("LimitExceeded", "RequestLimitExceeded")):
                message = "腾讯VOD额度或并发已达上限"
            elif code == "FailedOperation.InvalidVodUser":
                message = "腾讯云账号尚未开通VOD服务"
            elif code.startswith("ResourceInsufficient"):
                message = "腾讯VOD余额或资源不足"
            raise BusinessException(message, 424, provider_error={
                "provider": "tencent_vod", "provider_error_code": safe_code,
                "provider_request_id": str(exc.get_request_id() or "")[:200],
                "action": action,
            }) from None
        try:
            response = json.loads(raw)["Response"]
            if not isinstance(response, dict) or response.get("Error"):
                raise ValueError()
            return response
        except (ValueError, KeyError, TypeError):
            raise BusinessException("腾讯VOD返回无效响应，请查询原任务，勿重复提交", 424) from None


vod_client = VodClient()
