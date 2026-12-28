from __future__ import annotations

import re
from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PortraitAsset,
    PortraitAssetPage,
    PortraitAssetProviderError,
)


class RayixAssetApiClient:
    """RayiX native portrait asset client using the Ark-compatible API."""

    PATH = "/ark/v3/visual/assets"
    VERSION = "2024-01-01"
    VALID_STATUSES = {"Active", "Processing", "Failed"}
    ASSET_ID_PATTERN = re.compile(r"^ast-[A-Za-z0-9-]+$")
    GROUP_ID_PATTERN = re.compile(r"^[1-9][0-9]*$")

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.endpoint = str(
            settings.RAYIX_ENDPOINT if endpoint is None else endpoint
        ).strip().rstrip("/")
        self.api_key = str(
            settings.RAYIX_API_KEY if api_key is None else api_key
        ).strip()
        self.transport = transport

    def _configuration(self) -> tuple[str, str]:
        if not self.endpoint:
            raise PortraitAssetProviderError(
                "RAYIX_ENDPOINT未配置，请在AIEND环境变量中配置",
                error_code="RAYIX_ASSET_INVALID_CONFIG",
                status_code=503,
            )
        if not self.api_key:
            raise PortraitAssetProviderError(
                "RAYIX_API_KEY未配置，请在AIEND环境变量中配置",
                error_code="RAYIX_ASSET_INVALID_CONFIG",
                status_code=503,
            )
        return self.endpoint, self.api_key

    @staticmethod
    def _has_business_error(payload: dict[str, Any]) -> bool:
        metadata = payload.get("ResponseMetadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        nested_error = metadata.get("Error")
        nested_error = nested_error if isinstance(nested_error, dict) else {}
        direct_error = payload.get("Error") or payload.get("error")
        direct_error = direct_error if isinstance(direct_error, dict) else {}
        code = (
            payload.get("Code")
            or payload.get("code")
            or nested_error.get("Code")
            or nested_error.get("code")
            or direct_error.get("Code")
            or direct_error.get("code")
        )
        return str(code or "").strip() not in {"", "0", "200"}

    def _error_detail(self, payload: dict[str, Any]) -> tuple[str, str | None]:
        metadata = payload.get("ResponseMetadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        error = metadata.get("Error") or payload.get("Error") or payload.get("error")
        error = error if isinstance(error, dict) else payload
        code = str(error.get("Code") or error.get("code") or "")
        message = str(error.get("Message") or error.get("message") or payload.get("msg") or "")
        request_id = str(metadata.get("RequestId") or error.get("request_id") or payload.get("request_id") or "")
        # Retain diagnostic context, never signed source URLs or credentials.
        def safe(value: str) -> str:
            if self.api_key:
                value = value.replace(self.api_key, "[已隐藏]")
            value = re.sub(r"https?://[^\s\"'<>]+", "[链接已隐藏]", value, flags=re.I)
            value = re.sub(r"(?i)bearer\s+[^\s,;]+", "Bearer [已隐藏]", value)
            value = re.sub(r"(?i)(api[_-]?key|token|authorization|password|secret|signature|credential|cookie)([\s\"']*[:=][\s\"']*)[^\s,;\"'}]+", r"\1\2[已隐藏]", value)
            return value[:500]
        detail = safe(": ".join(part for part in (code, message) if part))
        safe_request_id = safe(request_id)
        # An identifier containing sensitive content is unusable after masking.
        return detail, request_id[:128] if request_id and safe_request_id == request_id else None

    def _call(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        endpoint, api_key = self._configuration()
        try:
            with httpx.Client(transport=self.transport) as client:
                response = client.post(
                    endpoint + self.PATH,
                    params={"Action": action, "Version": self.VERSION},
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=body,
                    timeout=httpx.Timeout(60, connect=10),
                )
        except httpx.TimeoutException as exc:
            message = (
                "Rayix素材创建响应超时；结果可能已受理，请勿重复上传并联系管理员核查"
                if action == "CreateAsset"
                else "Rayix素材状态查询超时，请稍后重试"
            )
            raise PortraitAssetProviderError(
                message,
                error_code=(
                    "RAYIX_ASSET_READ_TIMEOUT"
                    if action == "CreateAsset"
                    else "RAYIX_ASSET_QUERY_TIMEOUT"
                ),
                status_code=424 if action == "CreateAsset" else 504,
            ) from exc
        except httpx.HTTPError as exc:
            message = (
                "无法连接Rayix素材服务；结果可能不确定，请勿重复上传"
                if action == "CreateAsset"
                else "无法连接Rayix素材服务，请稍后重试"
            )
            raise PortraitAssetProviderError(
                message,
                error_code=(
                    "RAYIX_ASSET_CONNECTION_ERROR"
                    if action == "CreateAsset"
                    else "RAYIX_ASSET_QUERY_CONNECTION_ERROR"
                ),
                status_code=424 if action == "CreateAsset" else 502,
            ) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise PortraitAssetProviderError(
                "Rayix素材服务返回了非JSON响应",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            ) from exc
        if not isinstance(payload, dict):
            raise PortraitAssetProviderError(
                "Rayix素材服务响应结构不正确",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        if response.is_error or self._has_business_error(payload):
            status = response.status_code
            safe_status = status if status in {401, 403, 429} else 502
            operation = {
                "CreateAsset": "创建",
                "GetAsset": "查询",
                "ListAssets": "搜索",
            }.get(action, "调用")
            detail, request_id = self._error_detail(payload)
            raise PortraitAssetProviderError(
                f"Rayix素材{operation}失败（HTTP {status}）" + (f"：{detail}" if detail else ""),
                error_code=(
                    f"RAYIX_ASSET_HTTP_{status}"
                    if response.is_error
                    else "RAYIX_ASSET_BUSINESS_ERROR"
                ),
                status_code=safe_status,
                request_id=request_id,
            )
        result = payload.get("Result")
        if not isinstance(result, dict):
            raise PortraitAssetProviderError(
                "Rayix素材服务响应缺少Result",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        return result

    @staticmethod
    def _validate_group_id(value: str) -> int:
        value = str(value or "").strip()
        if not RayixAssetApiClient.GROUP_ID_PATTERN.fullmatch(value):
            raise ValueError("Rayix资产组ID格式不正确")
        return int(value)

    @staticmethod
    def _validate_asset_id(value: str) -> str:
        value = str(value or "").strip()
        if not RayixAssetApiClient.ASSET_ID_PATTERN.fullmatch(value):
            raise ValueError("Rayix素材ID格式不正确")
        return value

    @classmethod
    def _parse_asset(cls, value: Any) -> PortraitAsset:
        if not isinstance(value, dict):
            raise PortraitAssetProviderError(
                "Rayix素材详情响应结构不正确",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        asset_id = str(value.get("Id") or "").strip()
        group_id = str(value.get("GroupId") or "").strip()
        name = str(value.get("Name") or "").strip()
        asset_type = str(value.get("AssetType") or "").strip().capitalize()
        # Without Status this means registered in the library, not proven ready
        # for generation. RayixVideo reports an explicit readiness rejection to
        # the durable preparation queue when upstream processing is unfinished.
        raw_status = str(value.get("Status") or "").strip().lower()
        status = {
            "active": "Active",
            "processing": "Processing",
            "failed": "Failed",
        }.get(raw_status, "Active" if not raw_status else "")
        if (
            not cls.ASSET_ID_PATTERN.fullmatch(asset_id)
            or not cls.GROUP_ID_PATTERN.fullmatch(group_id)
            or not name
            or len(name) > 64
            or asset_type not in {"Image", "Video", "Audio"}
            or status not in cls.VALID_STATUSES
        ):
            raise PortraitAssetProviderError(
                "Rayix素材详情响应内容不正确",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        return PortraitAsset(
            project_name="",
            id=asset_id,
            group_id=group_id,
            name=name,
            asset_type=asset_type,
            status=status,
            url=str(value.get("URL") or "").strip() or None,
            error_code=(
                "RAYIX_ASSET_PROCESSING_FAILED" if status == "Failed" else None
            ),
            error_message=(
                "Rayix虚拟人像入库失败" if status == "Failed" else None
            ),
            create_time=str(value.get("CreateTime") or "").strip() or None,
            update_time=str(value.get("UpdateTime") or "").strip() or None,
        )

    def create_asset(
        self,
        *,
        group_id: str,
        source_url: str,
        name: str,
        asset_type: str = "Image",
        project_name: str | None = None,
    ) -> str:
        del project_name
        source_url = str(source_url or "").strip()
        name = str(name or "").strip()
        if not source_url.startswith("https://"):
            raise ValueError("Rayix素材URL必须是公网可访问的HTTPS地址")
        if not name or len(name) > 64:
            raise ValueError("Rayix素材名称必须是1到64个字符")
        if asset_type != "Image":
            raise ValueError("Rayix虚拟人像上传仅支持Image素材")
        result = self._call(
            "CreateAsset",
            {
                "URL": source_url,
                "Name": name,
                "AssetType": "Image",
                "GroupId": self._validate_group_id(group_id),
            },
        )
        asset_id = result.get("Id")
        if not isinstance(asset_id, str) or not self.ASSET_ID_PATTERN.fullmatch(
            asset_id.strip()
        ):
            raise PortraitAssetProviderError(
                "Rayix创建素材后未在Result.Id返回有效素材ID",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        return asset_id.strip()

    def get_asset(
        self, asset_id: str, *, project_name: str | None = None
    ) -> PortraitAsset:
        del project_name
        resolved_id = self._validate_asset_id(asset_id)
        result = self._call("GetAsset", {"Id": resolved_id})
        asset = self._parse_asset(result)
        if asset.id != resolved_id:
            raise PortraitAssetProviderError(
                "Rayix素材详情与请求ID不一致",
                error_code="RAYIX_ASSET_IDENTITY_MISMATCH",
            )
        return asset

    def list_assets(
        self,
        *,
        group_ids: list[str] | None = None,
        name: str | None = None,
        statuses: list[str] | None = None,
        group_type: str = "AIGC",
        page_number: int = 1,
        page_size: int = 100,
        project_name: str | None = None,
    ) -> PortraitAssetPage:
        del project_name
        if group_type != "AIGC" or page_number < 1 or not 1 <= page_size <= 100:
            raise ValueError("Rayix素材查询分页或分组类型不正确")
        # RayiX's Ark-shaped endpoint is not the Volcengine ListAssets API:
        # it accepts PageNo/Keyword and returns Assets/Total. Group/status/name
        # filters are applied locally because Keyword is only a fuzzy search.
        allowed_groups = None
        if group_ids:
            allowed_groups = {str(self._validate_group_id(value)) for value in group_ids}
        body: dict[str, Any] = {"PageNo": page_number, "PageSize": page_size}
        if name is not None:
            name = str(name).strip()
            if not name or len(name) > 64:
                raise ValueError("Rayix素材名称必须是1到64个字符")
            body["Keyword"] = name
        normalized_statuses = None
        if statuses:
            normalized_statuses = [str(value).strip() for value in statuses]
            if any(value not in self.VALID_STATUSES for value in normalized_statuses):
                raise ValueError("Rayix素材状态不正确")
        result = self._call("ListAssets", body)
        items = result.get("Assets", result.get("Items"))
        if not isinstance(items, list):
            raise PortraitAssetProviderError(
                "Rayix素材列表响应结构不正确",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        try:
            total_count = int(result.get("Total", result.get("TotalCount", len(items))))
            returned_page = int(result.get("PageNo", result.get("PageNumber", page_number)))
            returned_size = int(result.get("PageSize") or page_size)
        except (TypeError, ValueError) as exc:
            raise PortraitAssetProviderError(
                "Rayix素材列表分页响应不正确",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            ) from exc
        if total_count < 0 or returned_page < 1 or returned_size < 1:
            raise PortraitAssetProviderError(
                "Rayix素材列表分页响应不正确",
                error_code="RAYIX_ASSET_INVALID_RESPONSE",
            )
        parsed_items = tuple(self._parse_asset(item) for item in items)
        return PortraitAssetPage(
            items=tuple(
                item for item in parsed_items
                if (allowed_groups is None or item.group_id in allowed_groups)
                and (name is None or item.name == name)
                and (not normalized_statuses or item.status in normalized_statuses)
            ),
            total_count=total_count,
            page_number=returned_page,
            page_size=returned_size,
        )
