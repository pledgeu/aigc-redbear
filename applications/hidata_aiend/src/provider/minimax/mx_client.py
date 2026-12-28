from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import raise_received_response_error

logger = logging.getLogger(__name__)


class MxClient:
    """MiniMax HTTP client with isolated connections and safe error mapping."""

    CONNECT_ATTEMPTS = 3
    CONNECT_RETRY_DELAYS = (1, 2)

    def __init__(
        self,
        api_key: str | None = None,
        endpoint: str | None = None,
    ) -> None:
        configured_endpoint = (
            endpoint if endpoint is not None else settings.MINIMAX_ENDPOINT
        )
        self.endpoint = (configured_endpoint or "").strip().rstrip("/")
        configured_api_key = (
            api_key if api_key is not None else settings.MINIMAX_API_KEY
        )
        self.api_key = (configured_api_key or "").strip()

    @staticmethod
    def _build_client(
        timeout: tuple[float, float] | float,
    ) -> httpx.Client:
        if isinstance(timeout, tuple):
            connect_timeout, read_timeout = timeout
        else:
            connect_timeout = read_timeout = timeout

        return httpx.Client(
            timeout=httpx.Timeout(
                connect=float(connect_timeout),
                read=float(read_timeout),
                write=120.0,
                pool=float(connect_timeout),
            ),
            # MiniMax is an external service. Respect the deployment proxy
            # configuration while keeping the client local to one request.
            trust_env=True,
        )

    @staticmethod
    def _provider_error_code(
        payload: dict[str, Any],
    ) -> str:
        error = payload.get("error")
        if not isinstance(error, dict):
            return ""
        message = str(error.get("message") or "")
        match = re.search(
            r"\((\d{4,6})\)\s*$",
            message,
        )
        return match.group(1) if match else ""

    @staticmethod
    def _log_response_error(
        status_code: int,
        payload: dict[str, Any],
    ) -> None:
        error = payload.get("error")
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or "")
        # Provider responses may contain arbitrary text. Keep diagnostics
        # server-side, single-line and bounded; never log request headers or
        # the API key.
        safe_message = re.sub(
            r"[\x00-\x1f\x7f]+",
            " ",
            message,
        ).strip()[:500]
        logger.warning(
            "MiniMax request rejected: status=%s type=%s "
            "provider_code=%s request_id=%s message=%s",
            status_code,
            str(error.get("type") or "")[:100],
            MxClient._provider_error_code(payload),
            str(payload.get("request_id") or "")[:100],
            safe_message,
        )

    @staticmethod
    def _raise_response_error(
        status_code: int,
        payload: dict[str, Any],
    ) -> None:
        error = payload.get("error")
        error_type = (
            str(error.get("type") or "").strip() if isinstance(error, dict) else ""
        )
        provider_error_code = MxClient._provider_error_code(payload)

        if status_code == 401:
            raise BusinessException(
                "MiniMax服务鉴权失败，请检查服务配置",
                502,
            )
        if status_code == 402:
            raise BusinessException(
                "MiniMax账户余额或额度不足",
                402,
            )
        if status_code == 429:
            raise BusinessException(
                "MiniMax服务繁忙，请稍后重试",
                503,
            )
        if status_code == 422 or error_type == "unprocessable_entity_error":
            raise BusinessException(
                "MiniMax拒绝了包含敏感内容的生成请求",
                400,
            )
        if status_code == 400:
            if provider_error_code == "2056":
                raise BusinessException(
                    "MiniMax当前密钥没有可用的模型额度（错误码：2056）",
                    400,
                )
            code_suffix = (
                f"（错误码：{provider_error_code}）" if provider_error_code else ""
            )
            raise BusinessException(
                f"MiniMax拒绝了生成参数{code_suffix}",
                400,
            )
        if status_code >= 500:
            raise BusinessException(
                "MiniMax服务暂时不可用",
                503,
            )
        if status_code >= 400:
            raise BusinessException(
                "MiniMax生成请求失败",
                502,
            )

    def request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if not self.endpoint or not self.api_key:
            raise RuntimeError("MiniMax服务地址或当前接口所需的API密钥未配置")

        normalized_method = method.strip().upper()
        url = f"{self.endpoint}/{path.lstrip('/')}"
        headers = {
            "Authorization": (f"Bearer {self.api_key}"),
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(kwargs.pop("headers", {}))
        timeout = kwargs.pop(
            "timeout",
            (15, 120),
        )
        attempts = self.CONNECT_ATTEMPTS if normalized_method in {"GET", "HEAD"} else 1
        response: httpx.Response | None = None
        last_connect_error: httpx.HTTPError | None = None

        with self._build_client(timeout) as client:
            for attempt in range(attempts):
                try:
                    response = client.request(
                        normalized_method,
                        url,
                        headers=headers,
                        **kwargs,
                    )
                    break
                except httpx.ReadTimeout as exc:
                    # Retrying a create request after a read timeout can
                    # create and charge a duplicate provider task.
                    raise BusinessException(
                        "等待MiniMax服务响应超时",
                        504,
                    ) from exc
                except (
                    httpx.ConnectTimeout,
                    httpx.ConnectError,
                ) as exc:
                    last_connect_error = exc
                    if attempt < attempts - 1:
                        time.sleep(self.CONNECT_RETRY_DELAYS[attempt])
                except httpx.TimeoutException as exc:
                    raise BusinessException(
                        "等待MiniMax服务响应超时",
                        504,
                    ) from exc
                except httpx.HTTPError as exc:
                    raise BusinessException(
                        "无法连接MiniMax服务",
                        502,
                    ) from exc

        if response is None:
            message = (
                "无法连接MiniMax服务，已自动重试，请稍后再试"
                if attempts > 1
                else "无法连接MiniMax服务"
            )
            raise BusinessException(
                message,
                502,
            ) from last_connect_error

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException(
                "MiniMax返回了无效响应",
                502,
            ) from exc

        if not isinstance(payload, dict):
            raise BusinessException(
                "MiniMax返回了无效响应",
                502,
            )

        if response.status_code >= 400:
            self._log_response_error(
                response.status_code,
                payload,
            )
        raise_received_response_error(self._raise_response_error, response, payload)
        return payload


mx_client = MxClient()
mx_h3_client = MxClient()
