from typing import Any

import httpx

from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.outbound_tracing import (
    trace_outbound_request,
    traced_headers,
)


class AiendClient:
    """AIEND client owned by the Canvas backend team."""

    ENDPOINTS = {
        "text": "/hidata_aiend_text/generate",
        "image": "/hidata_aiend_image/generate",
        "video": "/hidata_aiend_video/generate",
        "audio": "/hidata_aiend_audio/generate",
    }

    def __init__(self) -> None:
        self.base_url = str(settings.HIDATA_AIEND_SERVICE_URL or "").rstrip("/")

    def mock_generate(self, request_id: str, prompt: str) -> dict[str, Any]:
        return self._post(
            "/internal/integration/mock/generate",
            {
                "request_id": request_id,
                "prompt": prompt,
                "capability": "text",
            },
            timeout=10,
        )

    def generate(self, modality: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Call one normalized AIEND capability, never a provider API."""
        endpoint = self.ENDPOINTS.get(modality.strip().lower())
        if endpoint is None:
            raise BusinessException("AIEND 能力类型不受支持", status_code=422)
        return self._post(endpoint, payload, timeout=1900)

    def _post(
        self, endpoint: str, payload: dict[str, Any], *, timeout: float
    ) -> dict[str, Any]:
        try:
            with trace_outbound_request(
                method="POST", target_service="hidata_aiend", path=endpoint
            ) as trace:
                response = httpx.post(
                    f"{self.base_url}{endpoint}",
                    json=payload,
                    headers=traced_headers({"Accept": "application/json"}),
                    timeout=timeout,
                )
                trace.capture_response(response)
        except httpx.RequestError as exc:
            raise BusinessException("Canvas 无法连接 AIEND", status_code=502) from exc

        try:
            response_payload = response.json()
        except ValueError as exc:
            raise BusinessException("AIEND 返回无效响应", status_code=502) from exc
        data = (
            response_payload.get("data") if isinstance(response_payload, dict) else None
        )
        success = (
            isinstance(response_payload, dict)
            and response_payload.get("success") is True
            and response_payload.get("code") == 200
        )
        if not response.is_success or not success or not isinstance(data, dict):
            message = (
                response_payload.get("message")
                if isinstance(response_payload, dict)
                else None
            )
            raise BusinessException(str(message or "AIEND 调用失败"), status_code=502)
        return data


aiend_client = AiendClient()
