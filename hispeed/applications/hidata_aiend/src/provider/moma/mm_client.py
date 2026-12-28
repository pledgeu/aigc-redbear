from __future__ import annotations

from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import raise_received_response_error


class MmClient:
    """移动云 MoMA Ark 兼容 REST 客户端。"""

    def __init__(self) -> None:
        self.endpoint = (settings.MOMA_ENDPOINT or "").strip().rstrip("/")
        self.api_key = (settings.MOMA_API_KEY or "").strip()

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("MOMA_ENDPOINT未配置")
        if not self.api_key:
            raise RuntimeError("MOMA_API_KEY未配置")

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
                timeout=kwargs.pop("timeout", httpx.Timeout(120.0, connect=15.0)),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise BusinessException("等待移动云MoMA响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接移动云MoMA服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("移动云MoMA返回了无效响应", 502) from exc

        if not isinstance(payload, dict):
            raise BusinessException("移动云MoMA返回了无效响应", 502)
        if response.status_code >= 400:
            raise_received_response_error(self._raise_response_error, response, payload)
        return payload

    def _build_url(self, path: str) -> str:
        normalized_path = path.strip().lstrip("/")
        if self.endpoint.lower().endswith(
            "/api/v3"
        ) and normalized_path.lower().startswith("api/v3/"):
            normalized_path = normalized_path[len("api/v3/") :]
        return f"{self.endpoint}/{normalized_path}"

    @staticmethod
    def _raise_response_error(status_code: int, payload: dict[str, Any]) -> None:
        error = payload.get("error")
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or payload.get("message") or "").strip()

        if status_code in {401, 403}:
            raise BusinessException("移动云MoMA鉴权失败，请检查API Key", 502)
        if status_code == 429:
            raise BusinessException("移动云MoMA服务繁忙，请稍后重试", 503)
        if status_code in {400, 422}:
            detail = f"：{message}" if message else ""
            raise BusinessException(f"移动云MoMA拒绝了生成参数{detail}", 400)
        if status_code >= 500:
            raise BusinessException("移动云MoMA服务暂时不可用", 503)
        detail = f"：{message}" if message else ""
        raise BusinessException(f"移动云MoMA请求失败{detail}", 502)


mm_client = MmClient()
