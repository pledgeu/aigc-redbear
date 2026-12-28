from urllib.parse import urlparse

import dashscope
import httpx
from loguru import logger

from applications.hidata_aiend.src.config.settings import (
    settings,
)
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import raise_received_response_error


class AlblClient:
    """
    阿里百炼 DashScope 客户端配置。

    API Key和Endpoint由Provider显式传给SDK，
    不修改DashScope全局配置，
    避免不同供应商或客户端配置互相污染。
    """

    def __init__(self):
        api_key = settings.ALIBAILIAN_API_KEY

        endpoint = settings.ALIBAILIAN_ENDPOINT

        if not isinstance(api_key, str) or not api_key.strip():
            raise RuntimeError("ALIBAILIAN_API_KEY未配置")

        if not isinstance(endpoint, str) or not endpoint.strip():
            raise RuntimeError("ALIBAILIAN_ENDPOINT未配置")

        endpoint = endpoint.strip().rstrip("/")

        parsed_endpoint = urlparse(endpoint)

        if parsed_endpoint.scheme != "https" or not parsed_endpoint.netloc:
            raise RuntimeError("ALIBAILIAN_ENDPOINT必须是有效的HTTPS地址")

        if parsed_endpoint.path.rstrip("/").endswith("/compatible-mode/v1"):
            raise RuntimeError(
                "ALIBAILIAN_ENDPOINT不能使用"
                "OpenAI兼容接口地址，"
                "请配置DashScope原生/api/v1地址"
            )

        if not parsed_endpoint.path.rstrip("/").endswith("/api/v1"):
            raise RuntimeError("ALIBAILIAN_ENDPOINT必须以/api/v1结尾")

        self._api_key = api_key.strip()
        self._endpoint = endpoint
        self._client = dashscope

    def get_dashscope_client(self):
        """
        获取DashScope SDK模块
        """
        return self._client

    def get_api_key(self) -> str:
        """
        获取阿里百炼 API Key。

        仅用于调用供应商SDK，
        不允许写入日志或响应。
        """
        return self._api_key

    def get_endpoint(self) -> str:
        """
        获取DashScope原生HTTP API地址
        """
        return self._endpoint

    def request(self, method: str, path: str, **kwargs) -> dict:
        """调用百炼原生HTTP API并统一处理网络与供应商错误。"""
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(kwargs.pop("headers", {}))

        try:
            response = httpx.request(
                method.strip().upper(),
                self._build_url(path),
                headers=headers,
                timeout=kwargs.pop("timeout", httpx.Timeout(60.0, connect=15.0)),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise BusinessException("等待阿里百炼响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接阿里百炼服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("阿里百炼返回了无效响应", 502) from exc
        if not isinstance(payload, dict):
            raise BusinessException("阿里百炼返回了无效响应", 502)
        if response.status_code >= 400:
            raise_received_response_error(self._raise_response_error, response, payload)
        return payload

    def _build_url(self, path: str) -> str:
        path = path.strip()
        if path.lower().startswith(("http://", "https://")):
            return path
        normalized_path = path.lstrip("/")
        if self._endpoint.lower().endswith(
            "/api/v1"
        ) and normalized_path.lower().startswith("api/v1/"):
            normalized_path = normalized_path[len("api/v1/") :]
        return f"{self._endpoint}/{normalized_path}"

    @staticmethod
    def _raise_response_error(status_code: int, payload: dict) -> None:
        output = payload.get("output")
        output = output if isinstance(output, dict) else {}
        error_code = str(output.get("code") or payload.get("code") or "").strip()
        request_id = str(payload.get("request_id") or "").strip()
        message = str(
            output.get("message")
            or payload.get("message")
            or payload.get("error")
            or ""
        ).strip()
        logger.error(
            "Alibaba Bailian request failed: status={}, code={}, request_id={}, "
            "message={}",
            status_code,
            error_code or "EMPTY",
            request_id or "EMPTY",
            message or "EMPTY",
        )
        if status_code in {400, 422}:
            raise BusinessException(
                f"阿里百炼拒绝了生成参数：{message}"
                if message
                else "阿里百炼拒绝了生成参数",
                400,
            )
        if status_code == 401:
            raise BusinessException("阿里百炼鉴权失败，请检查API Key和业务空间", 502)
        if status_code == 403:
            details = message or error_code
            raise BusinessException(
                f"阿里百炼拒绝模型访问：{details}"
                if details
                else "阿里百炼拒绝模型访问，请检查模型开通状态和业务空间权限",
                403,
            )
        if status_code == 429:
            raise BusinessException("阿里百炼服务繁忙，请稍后重试", 503)
        if status_code >= 500:
            raise BusinessException("阿里百炼服务暂时不可用", 503)
        raise BusinessException(
            f"阿里百炼请求失败：{message}" if message else "阿里百炼请求失败",
            502,
        )


albl_client = AlblClient()
