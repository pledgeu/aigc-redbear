import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)
from applications.shared.observability.outbound_tracing import (
    trace_outbound_request,
    traced_headers,
)


class StorageFunctionClient:
    """OSS 函数计算控制面客户端；不接收或转发文件内容。"""

    @staticmethod
    def _mock_upload_session(payload: dict[str, Any]) -> dict[str, Any]:
        object_key = str(payload["object_key"])
        return {
            "mode": "mock",
            "transfer": "browser-direct-to-oss",
            "method": "PUT",
            "upload_url": f"https://mock-oss.local/{object_key}?signed=development",
            "object_key": object_key,
            "expires_in": 900,
            "required_headers": {
                "Content-Type": payload["content_type"],
                "Content-Length": str(payload["content_length"]),
            },
        }

    def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        request_payload = {"action": action, **payload}
        if settings.OSS_TRANSFER_MOCK_ENABLED:
            if action == "health":
                return {"status": "ok", "mode": "mock"}
            if action == "issue_upload":
                return self._mock_upload_session(payload)
            if action == "transfer_remote":
                return {
                    "status": "completed",
                    "mode": "mock",
                    "transfer": "function-stream-to-oss",
                    "object_key": payload["object_key"],
                    "object_url": f"https://mock-oss.local/{payload['object_key']}",
                }
            if action == "verify_upload":
                object_key = str(payload["object_key"])
                return {
                    "status": "completed",
                    "mode": "mock",
                    "object_key": object_key,
                    "object_url": f"https://mock-oss.local/{object_key}",
                    "content_length": payload["content_length"],
                }

        url = str(settings.OSS_TRANSFER_FUNCTION_URL or "").strip()
        secret = str(settings.OSS_TRANSFER_FUNCTION_SECRET or "")
        if not url or not secret:
            raise BusinessException("OSS 云函数未配置", status_code=503)

        body = json.dumps(request_payload, separators=(",", ":"), ensure_ascii=False)
        timestamp = str(int(time.time()))
        signature = hmac.new(
            secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256
        ).hexdigest()
        try:
            with trace_outbound_request(
                method="POST", target_service="oss_transfer_function", path="/"
            ) as trace:
                response = httpx.post(
                    url,
                    content=body.encode(),
                    headers=traced_headers(
                        {
                            "Content-Type": "application/json",
                            "X-Hidata-Timestamp": timestamp,
                            "X-Hidata-Signature": signature,
                        }
                    ),
                    timeout=30,
                )
                trace.capture_response(response)
                response.raise_for_status()
                result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise BusinessException("OSS 云函数调用失败", status_code=502) from exc
        if not isinstance(result, dict):
            raise BusinessException("OSS 云函数响应无效", status_code=502)
        return result


storage_function_client = StorageFunctionClient()
