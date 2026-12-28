from __future__ import annotations

from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import raise_received_response_error


class SaClient:
    """xAI REST client (the project keeps ``spacex_ai`` as a legacy alias)."""

    def __init__(self) -> None:
        self.endpoint = (settings.SPACEXAI_ENDPOINT or "").strip().rstrip("/")
        self.api_key = (settings.SPACEXAI_API_KEY or "").strip()
        self.proxy = (settings.SPACEXAI_PROXY or "").strip()

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("SPACEXAI_ENDPOINT is not configured")
        if not self.api_key:
            raise RuntimeError("SPACEXAI_API_KEY is not configured")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(kwargs.pop("headers", {}))
        if self.proxy:
            kwargs.setdefault("proxy", self.proxy)

        try:
            response = httpx.request(
                method.strip().upper(),
                self._build_url(path),
                headers=headers,
                timeout=kwargs.pop("timeout", httpx.Timeout(120.0, connect=15.0)),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise BusinessException("等待xAI响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接xAI服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("xAI返回了无效响应", 502) from exc
        if not isinstance(payload, dict):
            raise BusinessException("xAI返回了无效响应", 502)
        if response.status_code >= 400:
            raise_received_response_error(self._raise_response_error, response, payload)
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
        message = str(error.get("message") or payload.get("message") or "").strip()
        if status_code in {400, 422}:
            raise BusinessException(
                f"xAI拒绝了生成参数：{message}" if message else "xAI拒绝了生成参数",
                400,
            )
        if status_code in {401, 403}:
            raise BusinessException("xAI鉴权失败，请检查API Key", 502)
        if status_code == 429:
            raise BusinessException("xAI服务繁忙，请稍后重试", 503)
        if status_code >= 500:
            raise BusinessException("xAI服务暂时不可用", 503)
        raise BusinessException(
            f"xAI请求失败：{message}" if message else "xAI请求失败", 502
        )


sa_client = SaClient()
