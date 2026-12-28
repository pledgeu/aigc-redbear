from __future__ import annotations

from threading import Lock
from typing import Any
from urllib.parse import quote, urlsplit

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


class CommonBackendClient:
    """通过 Common Backend 的公开接口创建和查询生成任务。"""

    _client: httpx.Client | None = None
    _client_lock = Lock()

    @staticmethod
    def _base_url() -> str:
        base_url = str(settings.HIDATA_COMMON_BACKEND_URL or "").strip().rstrip("/")
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise RuntimeError("HIDATA_COMMON_BACKEND_URL 配置无效")
        return base_url

    @staticmethod
    def _timeout_seconds() -> float:
        try:
            timeout_seconds = float(
                settings.HIDATA_COMMON_BACKEND_TIMEOUT_SECONDS or "15"
            )
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                "HIDATA_COMMON_BACKEND_TIMEOUT_SECONDS 必须是数字"
            ) from exc
        if timeout_seconds < 1 or timeout_seconds > 120:
            raise RuntimeError(
                "HIDATA_COMMON_BACKEND_TIMEOUT_SECONDS 必须在1到120秒之间"
            )
        return timeout_seconds

    @staticmethod
    def _get_client() -> httpx.Client:
        if CommonBackendClient._client is not None:
            return CommonBackendClient._client
        with CommonBackendClient._client_lock:
            if CommonBackendClient._client is None:
                CommonBackendClient._client = httpx.Client(
                    timeout=CommonBackendClient._timeout_seconds(),
                    limits=httpx.Limits(
                        max_connections=100,
                        max_keepalive_connections=20,
                        keepalive_expiry=30,
                    ),
                    follow_redirects=False,
                )
        return CommonBackendClient._client

    @staticmethod
    def close() -> None:
        with CommonBackendClient._client_lock:
            client = CommonBackendClient._client
            CommonBackendClient._client = None
        if client is not None:
            client.close()

    @staticmethod
    def _request(
        method: str,
        path: str,
        *,
        access_token: str | None = None,
        csrf_cookie_token: str | None = None,
        csrf_header_token: str | None = None,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        cookie_name = str(settings.JWT_COOKIE_NAME or "access_token")
        request_headers = traced_headers(headers)
        request_cookies: dict[str, str] = {}
        if access_token:
            request_cookies[cookie_name] = access_token
        if csrf_cookie_token:
            request_cookies["csrf_token"] = csrf_cookie_token
        if csrf_header_token:
            request_headers["X-CSRF-Token"] = csrf_header_token
        request_options: dict[str, Any] = {
            "method": method,
            "url": f"{CommonBackendClient._base_url()}{path}",
            "headers": request_headers,
            "cookies": request_cookies,
            "json": json,
        }
        if timeout_seconds is not None:
            request_options["timeout"] = timeout_seconds
        try:
            with trace_outbound_request(
                method=method, target_service="hidata_common_backend", path=path
            ) as trace:
                response = CommonBackendClient._get_client().request(**request_options)
                trace.capture_response(response)
        except httpx.RequestError as exc:
            raise BusinessException(
                message="生成服务暂时不可用，请稍后重试",
                status_code=503,
            ) from exc

        try:
            response_data = response.json()
        except ValueError as exc:
            raise BusinessException(
                message="生成服务返回了无效响应",
                status_code=502,
            ) from exc

        if not response.is_success:
            message = "生成服务请求失败"
            if isinstance(response_data, dict):
                candidate = response_data.get("message") or response_data.get("detail")
                if isinstance(candidate, str) and candidate.strip():
                    message = candidate.strip()
            status_code = response.status_code
            if status_code >= 500:
                status_code = 503
            raise BusinessException(message=message, status_code=status_code)

        if not isinstance(response_data, dict):
            raise BusinessException(
                message="生成服务返回了无效响应",
                status_code=502,
            )
        return response_data

    @staticmethod
    def check_health() -> bool:
        try:
            response = CommonBackendClient._request(
                "GET",
                "/health",
                timeout_seconds=2,
            )
        except BusinessException:
            return False
        return response.get("status") == "ok"

    @staticmethod
    def create_generation_task(
        *,
        access_token: str,
        csrf_cookie_token: str,
        csrf_header_token: str,
        idempotency_key: str,
        payload: dict[str, Any],
        expected_quote: int | None = None,
    ) -> dict[str, Any]:
        quote_data = CommonBackendClient._request(
            "POST",
            "/api/generation/quote",
            access_token=access_token,
            csrf_cookie_token=csrf_cookie_token,
            csrf_header_token=csrf_header_token,
            json=payload,
        )
        quote_token = str(quote_data.get("quote_token") or "")
        if not quote_token:
            raise BusinessException("生成服务未返回有效报价，未提交任务", status_code=502)
        return CommonBackendClient._request(
            "POST",
            "/api/generation/tasks",
            access_token=access_token,
            csrf_cookie_token=csrf_cookie_token,
            csrf_header_token=csrf_header_token,
            headers={
                "Idempotency-Key": idempotency_key,
                "X-Generation-Quote-Token": quote_token,
                **({"X-Generation-Expected-Point": str(expected_quote)} if expected_quote is not None else {}),
            },
            json=payload,
        )

    @staticmethod
    def get_generation_task(
        *,
        access_token: str,
        task_id: str,
    ) -> dict[str, Any]:
        return CommonBackendClient._request(
            "GET",
            f"/api/generation/tasks/{quote(task_id, safe='')}",
            access_token=access_token,
        )
