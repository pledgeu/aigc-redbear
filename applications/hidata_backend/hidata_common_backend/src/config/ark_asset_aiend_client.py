import re
from typing import Any

import requests

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.outbound_tracing import (
    trace_outbound_request,
    traced_headers,
)

ARK_ASSET_ID_PATTERN = re.compile(r"^(?:asset|ast)-[A-Za-z0-9-]+$")


class ArkAssetAiendClientError(Exception):
    """Common Backend调用AIEND素材接口时产生的安全异常。"""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "AIEND_ARK_ASSET_ERROR",
        status_code: int = 502,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class ArkAssetAiendClient:
    """虚拟人像素材专用 AIEND 内部客户端。"""

    CREATE_ENDPOINT = "/hidata_aiend_ark_assets/create"
    SEARCH_ENDPOINT = "/hidata_aiend_ark_assets/search"
    DETAIL_ENDPOINT = "/hidata_aiend_ark_assets/{asset_id}"
    CONNECT_TIMEOUT = 10
    READ_TIMEOUT = 75

    def __init__(self, base_url: str | None = None) -> None:
        resolved_base_url = (
            settings.HIDATA_AIEND_SERVICE_URL if base_url is None else base_url
        )
        self.base_url = str(resolved_base_url or "").strip().rstrip("/")

        if not self.base_url:
            raise ArkAssetAiendClientError(
                "AIEND服务地址未配置",
                error_code="AIEND_CONFIG_MISSING",
                status_code=500,
            )

    @staticmethod
    def _safe_message(response_data: Any, default: str) -> str:
        if not isinstance(response_data, dict):
            return default

        message = response_data.get("message")

        if not isinstance(message, str) or not message.strip():
            return default

        return message.strip()[:500]

    def _request_json(
        self,
        *,
        method: str,
        endpoint: str,
        payload: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        request_method = requests.post if method == "POST" else requests.get

        try:
            with trace_outbound_request(
                method=method, target_service="hidata_aiend", path=endpoint
            ) as trace:
                response = request_method(
                    f"{self.base_url}{endpoint}",
                    json=payload,
                    params=params,
                    headers=traced_headers(
                        {
                            "Accept": "application/json",
                            "Content-Type": "application/json",
                        }
                    ),
                    timeout=(self.CONNECT_TIMEOUT, self.READ_TIMEOUT),
                )
                trace.capture_response(response)
        except requests.ConnectTimeout as exc:
            raise ArkAssetAiendClientError(
                "连接AIEND素材服务超时",
                error_code="AIEND_ARK_ASSET_CONNECT_TIMEOUT",
                status_code=504,
            ) from exc
        except requests.ReadTimeout as exc:
            raise ArkAssetAiendClientError(
                "等待AIEND素材服务响应超时",
                error_code="AIEND_ARK_ASSET_READ_TIMEOUT",
                status_code=504,
            ) from exc
        except requests.ConnectionError as exc:
            raise ArkAssetAiendClientError(
                "无法连接AIEND素材服务",
                error_code="AIEND_ARK_ASSET_CONNECTION_ERROR",
            ) from exc
        except requests.RequestException as exc:
            raise ArkAssetAiendClientError(
                "调用AIEND素材服务失败",
                error_code="AIEND_ARK_ASSET_REQUEST_ERROR",
            ) from exc

        try:
            response_data = response.json()
        except ValueError as exc:
            raise ArkAssetAiendClientError(
                "AIEND素材服务返回了非JSON响应",
                error_code="AIEND_ARK_ASSET_INVALID_RESPONSE",
            ) from exc

        if not response.ok:
            raise ArkAssetAiendClientError(
                self._safe_message(response_data, "AIEND素材服务请求失败"),
                error_code=f"AIEND_ARK_ASSET_HTTP_{response.status_code}",
            )

        if (
            not isinstance(response_data, dict)
            or response_data.get("success") is not True
            or response_data.get("code") != 200
        ):
            raise ArkAssetAiendClientError(
                self._safe_message(response_data, "AIEND素材服务业务处理失败"),
                error_code="AIEND_ARK_ASSET_BUSINESS_ERROR",
            )

        data = response_data.get("data")

        if not isinstance(data, dict):
            raise ArkAssetAiendClientError(
                "AIEND素材服务响应缺少有效data",
                error_code="AIEND_ARK_ASSET_INVALID_DATA",
            )

        return data

    @staticmethod
    def _validate_asset_detail(data: Any) -> dict[str, Any]:
        required_fields = (
            "asset_id",
            "group_id",
            "name",
            "asset_type",
            "status",
        )

        if not isinstance(data, dict) or any(
            not isinstance(data.get(field), str) for field in required_fields
        ):
            raise ArkAssetAiendClientError(
                "AIEND素材详情响应结构不正确",
                error_code="AIEND_ARK_ASSET_INVALID_DATA",
            )

        if not ARK_ASSET_ID_PATTERN.fullmatch(data["asset_id"]) or data[
            "status"
        ] not in {"Active", "Processing", "Failed"}:
            raise ArkAssetAiendClientError(
                "AIEND素材详情响应内容不正确",
                error_code="AIEND_ARK_ASSET_INVALID_DATA",
            )

        return data

    def create_asset(self, payload: dict[str, Any]) -> dict[str, str]:
        """提交非幂等的素材创建请求，不自动重试。"""
        data = self._request_json(
            method="POST",
            endpoint=self.CREATE_ENDPOINT,
            payload=payload,
        )
        asset_id = data.get("asset_id") if isinstance(data, dict) else None
        status = data.get("status") if isinstance(data, dict) else None

        if (
            not isinstance(asset_id, str)
            or not ARK_ASSET_ID_PATTERN.fullmatch(asset_id)
            or status != "Processing"
        ):
            raise ArkAssetAiendClientError(
                "AIEND素材创建响应结构不正确",
                error_code="AIEND_ARK_ASSET_INVALID_DATA",
            )

        return {"asset_id": asset_id, "status": status}

    def get_asset(
        self,
        asset_id: str,
        project_name: str,
        provider_code: str,
    ) -> dict[str, Any]:
        data = self._request_json(
            method="GET",
            endpoint=self.DETAIL_ENDPOINT.format(asset_id=asset_id),
            params={
                "project_name": project_name,
                "provider_code": provider_code,
            },
        )

        return self._validate_asset_detail(data)

    def search_assets(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        data = self._request_json(
            method="POST",
            endpoint=self.SEARCH_ENDPOINT,
            payload=payload,
        )
        items = data.get("items")
        total_count = data.get("total_count")

        if not isinstance(items, list) or not isinstance(total_count, int):
            raise ArkAssetAiendClientError(
                "AIEND素材搜索响应结构不正确",
                error_code="AIEND_ARK_ASSET_INVALID_DATA",
            )

        return [self._validate_asset_detail(item) for item in items]
