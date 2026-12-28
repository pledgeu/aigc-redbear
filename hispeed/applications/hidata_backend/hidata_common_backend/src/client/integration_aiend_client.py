from typing import Any

import requests

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.outbound_tracing import (
    trace_outbound_request,
    traced_headers,
)


class IntegrationAiendClientError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class IntegrationAiendClient:
    """Small internal client dedicated to AIEND integration diagnostics."""

    CONNECT_TIMEOUT = 2
    READ_TIMEOUT = 10

    def __init__(self, base_url: str | None = None):
        resolved_url = (
            settings.HIDATA_AIEND_SERVICE_URL if base_url is None else base_url
        )
        self.base_url = str(resolved_url or "").strip().rstrip("/")
        if not self.base_url:
            raise RuntimeError("HIDATA_AIEND_SERVICE_URL未配置")

    @staticmethod
    def _extract_data(response: requests.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise IntegrationAiendClientError("AIEND返回了非JSON响应") from exc

        if not response.ok or not isinstance(payload, dict):
            message = payload.get("message") if isinstance(payload, dict) else None
            raise IntegrationAiendClientError(
                str(message or "AIEND联调请求失败"),
                status_code=502,
            )

        data = payload.get("data")
        if payload.get("success") is not True or not isinstance(data, dict):
            raise IntegrationAiendClientError("AIEND联调响应结构不正确")
        return data

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            kwargs["headers"] = traced_headers(kwargs.get("headers"))
            with trace_outbound_request(
                method=method, target_service="hidata_aiend", path=path
            ) as trace:
                response = requests.request(
                    method,
                    f"{self.base_url}{path}",
                    timeout=(self.CONNECT_TIMEOUT, self.READ_TIMEOUT),
                    **kwargs,
                )
                trace.capture_response(response)
        except requests.Timeout as exc:
            raise IntegrationAiendClientError("AIEND联调请求超时", 504) from exc
        except requests.ConnectionError as exc:
            raise IntegrationAiendClientError("无法连接AIEND服务", 502) from exc
        except requests.RequestException as exc:
            raise IntegrationAiendClientError("AIEND联调请求失败", 502) from exc
        return self._extract_data(response)

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/internal/integration/health")

    def generate_mock(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST",
            "/internal/integration/mock/generate",
            json=payload,
        )


integration_aiend_client = IntegrationAiendClient()
