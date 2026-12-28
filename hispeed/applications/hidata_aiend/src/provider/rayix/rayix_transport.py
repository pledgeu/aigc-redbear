"""One-attempt RayiX transport: ambiguous POSTs are never retried."""

from urllib.parse import urlsplit

import requests

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.utils.exception import BusinessException


class RayixTransport:
    def __init__(self, *, minimax=False):
        self.minimax = minimax

    def request(self, method, path, **kwargs):
        endpoint = (get_env("RAYIX_ENDPOINT") or "").strip().rstrip("/")
        key_setting = "RAYIX_MINIMAX_H3_API_KEY" if self.minimax else "RAYIX_API_KEY"
        key = (get_env(key_setting) or "").strip()
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
            or not key
        ):
            raise BusinessException(
                "请配置RAYIX_ENDPOINT HTTPS根地址与对应API Key", 424
            )
        kwargs.pop("timeout", None)
        if self.minimax:
            path = "/minimax" + path
        try:
            response = requests.request(
                method,
                endpoint + path,
                headers={"Authorization": "Bearer " + key},
                timeout=(10, 120),
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException:
            raise BusinessException(
                "RayiX连接结果不确定，未自动重复提交，请核查供应商调用记录"
                if method == "POST"
                else "RayiX任务查询暂时失败",
                424,
            ) from None
        if response.status_code >= 300:
            raise BusinessException(
                "RayiX拒绝请求，请核查渠道权限、额度与任务状态；未自动重复提交",
                424,
                provider_error={
                    "provider": "rayix",
                    "status_code": response.status_code,
                },
            )
        try:
            payload = response.json()
        except ValueError:
            raise BusinessException("RayiX返回无效响应，未自动重复提交", 424) from None
        if not isinstance(payload, dict):
            raise BusinessException("RayiX返回无效响应，未自动重复提交", 424)
        base = payload.get("base_resp")
        if isinstance(base, dict) and base.get("status_code") not in (None, 0, "0"):
            raise BusinessException("RayiX MiniMax拒绝请求，请核查供应商调用记录", 424)
        return payload
