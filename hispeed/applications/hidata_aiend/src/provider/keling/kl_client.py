from __future__ import annotations

from typing import Any

import httpx
from loguru import logger

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import has_submission_identity, raise_received_response_error


class KlClient:
    """可灵 AI Bearer API Key HTTP 客户端。"""

    def __init__(self) -> None:
        self.endpoint = (settings.KELING_ENDPOINT or "").strip().rstrip("/")
        self.api_key = (settings.KELING_API_KEY or "").strip()

    def request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("KELING_ENDPOINT未配置")
        if not self.api_key:
            raise RuntimeError("KELING_API_KEY未配置")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(kwargs.pop("headers", {}))

        try:
            response = httpx.request(
                method.strip().upper(),
                f"{self.endpoint}/{path.lstrip('/')}",
                headers=headers,
                timeout=kwargs.pop("timeout", httpx.Timeout(120.0, connect=15.0)),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise BusinessException("等待可灵AI响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接可灵AI服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("可灵AI返回了无效响应", 502) from exc

        if not isinstance(payload, dict):
            raise BusinessException("可灵AI返回了无效响应", 502)
        if response.status_code >= 400:
            raise_received_response_error(self._raise_response_error, response, payload)

        provider_code = payload.get("code")
        if provider_code not in {None, 0, "0"}:
            message = str(payload.get("message") or "").strip()
            raise BusinessException(
                f"可灵AI拒绝了请求：{message}" if message else "可灵AI拒绝了请求",
                400,
                provider_error={"submission_has_task_id": has_submission_identity(payload)},
            )
        return payload

    @staticmethod
    def _raise_response_error(
        status_code: int,
        payload: dict[str, Any],
    ) -> None:
        message = str(payload.get("message") or "").strip()
        logger.bind(provider="keling", provider_status_code=status_code).warning(
            "可灵AI请求失败，message={}", message[:1000]
        )
        if status_code in {401, 403}:
            raise BusinessException("可灵AI鉴权失败，请检查API Key", 502)
        if status_code == 429:
            if "balance not enough" in message.lower():
                raise BusinessException("可灵AI账户余额不足，请充值后重试", 402)
            raise BusinessException("可灵AI服务繁忙，请稍后重试", 503)
        if status_code in {400, 422}:
            raise BusinessException(
                f"可灵AI拒绝了生成参数：{message}"
                if message
                else "可灵AI拒绝了生成参数",
                400,
            )
        if status_code >= 500:
            raise BusinessException("可灵AI服务暂时不可用", 503)
        raise BusinessException(
            f"可灵AI请求失败：{message}" if message else "可灵AI请求失败",
            502,
        )


kl_client = KlClient()
