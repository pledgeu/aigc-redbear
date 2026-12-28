from __future__ import annotations

from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException


class MsClient:
    """月之暗面 Kimi OpenAI 兼容 REST 客户端。"""

    def __init__(self) -> None:
        self.endpoint = (settings.MOONSHOT_ENDPOINT or "").strip().rstrip("/")
        self.api_key = (settings.MOONSHOT_API_KEY or "").strip()

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("MOONSHOT_ENDPOINT未配置")
        if not self.api_key:
            raise RuntimeError("MOONSHOT_API_KEY未配置")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(kwargs.pop("headers", {}))

        try:
            response = httpx.request(
                method.strip().upper(),
                self._build_url(path),
                headers=headers,
                timeout=kwargs.pop("timeout", httpx.Timeout(600.0, connect=15.0)),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise BusinessException("等待Kimi响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接Kimi服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("Kimi返回了无效响应", 502) from exc
        if not isinstance(payload, dict):
            raise BusinessException("Kimi返回了无效响应", 502)
        if response.status_code >= 400:
            self._raise_response_error(response.status_code, payload)
        return payload

    def _build_url(self, path: str) -> str:
        normalized_path = path.strip().lstrip("/")
        if self.endpoint.lower().endswith("/v1") and normalized_path.lower().startswith(
            "v1/"
        ):
            normalized_path = normalized_path[len("v1/") :]
        return f"{self.endpoint}/{normalized_path}"

    @staticmethod
    def _raise_response_error(status_code: int, payload: dict[str, Any]) -> None:
        error = payload.get("error")
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or "").strip()
        error_type = str(error.get("type") or error.get("code") or "").strip()

        if status_code in {401, 403}:
            raise BusinessException("Kimi鉴权失败，请检查API Key", 502)
        if status_code == 429:
            if error_type in {
                "exceeded_current_quota_error",
                "insufficient_quota",
            }:
                raise BusinessException("Kimi账户额度不足，请充值或检查套餐", 402)
            raise BusinessException("Kimi服务繁忙，请稍后重试", 503)
        if status_code in {400, 422}:
            detail = f"：{message}" if message else ""
            raise BusinessException(f"Kimi拒绝了生成参数{detail}", 400)
        if status_code >= 500:
            raise BusinessException("Kimi服务暂时不可用", 503)
        detail = f"：{message}" if message else ""
        raise BusinessException(f"Kimi服务请求失败{detail}", 502)


ms_client = MsClient()
