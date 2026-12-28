from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import raise_received_response_error

logger = logging.getLogger(__name__)


class OasClient:
    """OasisAPI REST client using the documented Bearer-token protocol."""

    def __init__(self) -> None:
        self.endpoint = (settings.OASIS_ENDPOINT or "").strip().rstrip("/")
        self.api_key = (settings.OASIS_API_KEY or "").strip()

    def request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("OASIS_ENDPOINT未配置")
        if not self.api_key:
            raise RuntimeError("OASIS_API_KEY未配置")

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
            raise BusinessException("等待OasisAPI响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接OasisAPI服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("OasisAPI返回了无效响应", 502) from exc

        if not isinstance(payload, dict):
            raise BusinessException("OasisAPI返回了无效响应", 502)
        if response.status_code >= 400:
            self._log_response_error(response.status_code, payload)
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
    def _log_response_error(
        status_code: int,
        payload: dict[str, Any],
    ) -> None:
        error = payload.get("error")
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or payload.get("message") or "")
        safe_message = re.sub(r"[\x00-\x1f\x7f]+", " ", message).strip()[:500]
        logger.warning(
            "OasisAPI request rejected: status=%s type=%s code=%s message=%s",
            status_code,
            str(error.get("type") or "")[:100],
            str(error.get("code") or payload.get("code") or "")[:100],
            safe_message,
        )

    @staticmethod
    def _raise_response_error(
        status_code: int,
        payload: dict[str, Any],
    ) -> None:
        error = payload.get("error")
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or payload.get("message") or "").strip()

        if status_code == 401:
            raise BusinessException("OasisAPI鉴权失败，请检查API Key", 502)
        if status_code == 403:
            raise BusinessException(
                "OasisAPI拒绝访问当前模型或功能，请检查模型权限与账户额度",
                403,
            )
        if status_code == 402:
            raise BusinessException("OasisAPI账户余额或额度不足", 402)
        if status_code == 429:
            raise BusinessException("OasisAPI服务繁忙，请稍后重试", 503)
        if status_code in {400, 422}:
            raise BusinessException(
                f"OasisAPI拒绝了生成参数：{message}"
                if message
                else "OasisAPI拒绝了生成参数",
                400,
            )
        if status_code >= 500:
            raise BusinessException("OasisAPI服务暂时不可用", 503)
        raise BusinessException(
            f"OasisAPI请求失败：{message}" if message else "OasisAPI请求失败",
            502,
        )


oas_client = OasClient()
