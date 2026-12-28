import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.huoshanfangzhou.volcengine_signer import (
    VolcengineHmacSigner,
)
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PORTRAIT_ASSET_GROUP_ID_PATTERN,
    PORTRAIT_ASSET_ID_PATTERN,
    PortraitAsset,
    PortraitAssetPage,
    PortraitAssetProviderError,
)

ARK_ASSET_ID_PATTERN = PORTRAIT_ASSET_ID_PATTERN
ARK_GROUP_ID_PATTERN = PORTRAIT_ASSET_GROUP_ID_PATTERN
ArkAsset = PortraitAsset
ArkAssetPage = PortraitAssetPage


class ArkAssetApiError(PortraitAssetProviderError):
    """
    火山方舟素材OpenAPI可安全传递给上层的异常。

    不保存或暴露供应商原始响应体，避免第三方信息和请求细节泄漏。
    """


@dataclass(frozen=True, slots=True)
class ArkAssetApiConfig:
    endpoint: str
    access_key_id: str
    secret_access_key: str
    region: str = "cn-beijing"
    project_name: str = "default"
    timeout_seconds: float = 60.0

    @classmethod
    def from_settings(cls) -> "ArkAssetApiConfig":
        raw_timeout = settings.HUOSHANFANGZHOU_ASSET_TIMEOUT_SECONDS

        try:
            timeout_seconds = float((raw_timeout or "").strip())
        except ValueError as exc:
            raise ArkAssetApiError(
                "火山方舟素材服务超时配置不正确",
                error_code="ARK_ASSET_INVALID_CONFIG",
                status_code=500,
            ) from exc

        return cls(
            endpoint=settings.HUOSHANFANGZHOU_ASSET_ENDPOINT or "",
            access_key_id=settings.HUOSHANYINQING_ACCESS_KEY_ID or "",
            secret_access_key=settings.HUOSHANYINQING_SECRET_ACCESS_KEY or "",
            region=settings.HUOSHANFANGZHOU_ASSET_REGION or "",
            project_name=settings.HUOSHANFANGZHOU_ASSET_PROJECT_NAME or "",
            timeout_seconds=timeout_seconds,
        ).validated()

    def validated(self) -> "ArkAssetApiConfig":
        endpoint = self.endpoint.strip().rstrip("/")
        parsed_endpoint = urlsplit(endpoint)

        if parsed_endpoint.scheme != "https" or not parsed_endpoint.netloc:
            raise ArkAssetApiError(
                "火山方舟素材服务地址配置不正确",
                error_code="ARK_ASSET_INVALID_CONFIG",
                status_code=500,
            )

        if parsed_endpoint.path not in {"", "/"} or parsed_endpoint.query:
            raise ArkAssetApiError(
                "火山方舟素材服务地址不能包含路径或查询参数",
                error_code="ARK_ASSET_INVALID_CONFIG",
                status_code=500,
            )

        if not self.access_key_id.strip() or not self.secret_access_key.strip():
            raise ArkAssetApiError(
                "火山方舟素材服务未配置IAM访问凭证",
                error_code="ARK_ASSET_CREDENTIALS_MISSING",
                status_code=503,
            )

        if not self.region.strip() or not self.project_name.strip():
            raise ArkAssetApiError(
                "火山方舟素材服务区域或项目配置不正确",
                error_code="ARK_ASSET_INVALID_CONFIG",
                status_code=500,
            )

        if self.timeout_seconds <= 0:
            raise ArkAssetApiError(
                "火山方舟素材服务超时配置不正确",
                error_code="ARK_ASSET_INVALID_CONFIG",
                status_code=500,
            )

        return ArkAssetApiConfig(
            endpoint=endpoint,
            access_key_id=self.access_key_id.strip(),
            secret_access_key=self.secret_access_key.strip(),
            region=self.region.strip(),
            project_name=self.project_name.strip(),
            timeout_seconds=self.timeout_seconds,
        )


class ArkAssetApiClient:
    """
    火山方舟素材资产OpenAPI客户端。

    CreateAsset属于非幂等异步写操作，本客户端不做自动重试。
    """

    API_VERSION = "2024-01-01"
    SERVICE = "ark"
    ASSET_TYPES = {"Image", "Video", "Audio"}
    ASSET_STATUSES = {"Active", "Processing", "Failed"}
    GROUP_TYPES = {"AIGC", "LivenessFace"}

    def __init__(
        self,
        config: ArkAssetApiConfig | None = None,
        *,
        http_client: httpx.Client | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = (config or ArkAssetApiConfig.from_settings()).validated()
        self.http_client = http_client
        self.clock = clock or (lambda: datetime.now(UTC))
        self.signer = VolcengineHmacSigner(
            access_key_id=self.config.access_key_id,
            secret_access_key=self.config.secret_access_key,
            region=self.config.region,
            service=self.SERVICE,
        )

    @staticmethod
    def _require_identifier(
        value: str, pattern: re.Pattern[str], field_name: str
    ) -> str:
        normalized = value.strip()

        if not pattern.fullmatch(normalized):
            raise ValueError(f"{field_name}格式不正确")

        return normalized

    @staticmethod
    def _require_name(value: str) -> str:
        normalized = value.strip()

        if not normalized or len(normalized) > 64:
            raise ValueError("素材名称必须是1到64个字符")

        return normalized

    @staticmethod
    def _require_public_url(value: str) -> str:
        normalized = value.strip()
        parsed_url = urlsplit(normalized)

        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise ValueError("素材URL必须是公共可访问的HTTPS地址")

        if parsed_url.username or parsed_url.password:
            raise ValueError("素材URL不能包含用户名或密码")

        return normalized

    def _resolve_project_name(self, project_name: str | None) -> str:
        normalized = (
            self.config.project_name if project_name is None else project_name
        ).strip()

        if not normalized:
            raise ValueError("project_name不能为空")

        return normalized

    @staticmethod
    def _extract_result(response_data: Any) -> dict[str, Any]:
        if not isinstance(response_data, dict):
            raise ArkAssetApiError(
                "火山方舟素材服务返回了无效响应",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            )

        result = response_data.get("Result")

        if not isinstance(result, dict):
            raise ArkAssetApiError(
                "火山方舟素材服务响应缺少Result",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            )

        return result

    @staticmethod
    def _safe_request_id(response_data: Any) -> str | None:
        if not isinstance(response_data, dict):
            return None

        metadata = response_data.get("ResponseMetadata")

        if not isinstance(metadata, dict):
            return None

        request_id = metadata.get("RequestId")

        return request_id if isinstance(request_id, str) else None

    @classmethod
    def _raise_remote_error(
        cls,
        *,
        response: httpx.Response,
        response_data: Any,
    ) -> None:
        metadata = (
            response_data.get("ResponseMetadata")
            if isinstance(response_data, dict)
            else None
        )
        remote_error = metadata.get("Error") if isinstance(metadata, dict) else None
        remote_code = (
            remote_error.get("Code") if isinstance(remote_error, dict) else None
        )
        error_code = (
            remote_code if isinstance(remote_code, str) else "ARK_ASSET_HTTP_ERROR"
        )
        request_id = cls._safe_request_id(response_data)

        if response.status_code in {401, 403} or any(
            marker in error_code.lower()
            for marker in ("accesskey", "signature", "credential", "unauthorized")
        ):
            raise ArkAssetApiError(
                "火山方舟素材服务鉴权失败",
                error_code=error_code,
                status_code=502,
                request_id=request_id,
            )

        if response.status_code == 429 or any(
            marker in error_code.lower()
            for marker in ("ratelimit", "limitexceeded", "throttl")
        ):
            raise ArkAssetApiError(
                "火山方舟素材服务繁忙，请稍后重试",
                error_code=error_code,
                status_code=503,
                request_id=request_id,
            )

        raise ArkAssetApiError(
            "火山方舟素材服务请求失败",
            error_code=error_code,
            status_code=502,
            request_id=request_id,
        )

    def _post_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        request_body = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        url = f"{self.config.endpoint}/?Action={action}&Version={self.API_VERSION}"
        headers = self.signer.sign(
            method="POST",
            url=url,
            headers={"Content-Type": "application/json"},
            body=request_body,
            request_datetime=self.clock(),
        )

        try:
            if self.http_client is not None:
                response = self.http_client.post(
                    url,
                    content=request_body,
                    headers=headers,
                )
            else:
                with httpx.Client(
                    timeout=httpx.Timeout(self.config.timeout_seconds),
                ) as client:
                    response = client.post(
                        url,
                        content=request_body,
                        headers=headers,
                    )
        except httpx.ReadTimeout as exc:
            raise ArkAssetApiError(
                "等待火山方舟素材服务响应超时",
                error_code="ARK_ASSET_READ_TIMEOUT",
                status_code=504,
            ) from exc
        except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
            raise ArkAssetApiError(
                "无法连接火山方舟素材服务",
                error_code="ARK_ASSET_CONNECTION_ERROR",
                status_code=502,
            ) from exc
        except httpx.HTTPError as exc:
            raise ArkAssetApiError(
                "调用火山方舟素材服务失败",
                error_code="ARK_ASSET_HTTP_ERROR",
                status_code=502,
            ) from exc

        try:
            response_data = response.json()
        except ValueError as exc:
            raise ArkAssetApiError(
                "火山方舟素材服务返回了非JSON响应",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            ) from exc

        metadata = (
            response_data.get("ResponseMetadata")
            if isinstance(response_data, dict)
            else None
        )
        has_remote_error = isinstance(metadata, dict) and isinstance(
            metadata.get("Error"), dict
        )

        if not response.is_success or has_remote_error:
            self._raise_remote_error(response=response, response_data=response_data)

        return self._extract_result(response_data)

    @staticmethod
    def _parse_asset(data: Any) -> ArkAsset:
        if not isinstance(data, dict):
            raise ArkAssetApiError(
                "火山方舟素材信息结构不正确",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            )

        required_fields = ("Id", "GroupId", "Name", "AssetType", "Status")

        if any(not isinstance(data.get(field), str) for field in required_fields):
            raise ArkAssetApiError(
                "火山方舟素材信息缺少必要字段",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            )

        error = data.get("Error")
        error_code = error.get("Code") if isinstance(error, dict) else None
        error_message = error.get("Message") if isinstance(error, dict) else None

        return ArkAsset(
            id=data["Id"],
            group_id=data["GroupId"],
            name=data["Name"],
            asset_type=data["AssetType"],
            status=data["Status"],
            project_name=(
                data.get("ProjectName")
                if isinstance(data.get("ProjectName"), str)
                else ""
            ),
            url=data.get("URL") if isinstance(data.get("URL"), str) else None,
            error_code=error_code if isinstance(error_code, str) else None,
            error_message=(error_message if isinstance(error_message, str) else None),
            create_time=(
                data.get("CreateTime")
                if isinstance(data.get("CreateTime"), str)
                else None
            ),
            update_time=(
                data.get("UpdateTime")
                if isinstance(data.get("UpdateTime"), str)
                else None
            ),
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
        """
        异步创建素材并返回Asset ID，不等待远端预处理完成。
        """
        normalized_group_id = self._require_identifier(
            group_id, ARK_GROUP_ID_PATTERN, "group_id"
        )
        normalized_asset_type = asset_type.strip()

        if normalized_asset_type not in self.ASSET_TYPES:
            raise ValueError("asset_type必须是Image、Video或Audio")

        result = self._post_action(
            "CreateAsset",
            {
                "GroupId": normalized_group_id,
                "URL": self._require_public_url(source_url),
                "Name": self._require_name(name),
                "AssetType": normalized_asset_type,
                "ProjectName": self._resolve_project_name(project_name),
            },
        )
        asset_id = result.get("Id")

        if not isinstance(asset_id, str) or not ARK_ASSET_ID_PATTERN.fullmatch(
            asset_id
        ):
            raise ArkAssetApiError(
                "火山方舟创建素材后未返回有效Asset ID",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            )

        return asset_id

    def get_asset(
        self,
        asset_id: str,
        *,
        project_name: str | None = None,
    ) -> ArkAsset:
        """
        查询素材预处理状态；Failed状态下同时保留Error.Code和Error.Message。
        """
        result = self._post_action(
            "GetAsset",
            {
                "Id": self._require_identifier(
                    asset_id, ARK_ASSET_ID_PATTERN, "asset_id"
                ),
                "ProjectName": self._resolve_project_name(project_name),
            },
        )

        return self._parse_asset(result)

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
    ) -> ArkAssetPage:
        """
        查询素材列表，用于稳定名称查重、固定组容量检查和远端对账。
        """
        if page_number < 1:
            raise ValueError("page_number不能小于1")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size必须在1到100之间")
        if group_type not in self.GROUP_TYPES:
            raise ValueError("group_type不正确")

        asset_filter: dict[str, Any] = {"GroupType": group_type}

        if group_ids:
            asset_filter["GroupIds"] = [
                self._require_identifier(group_id, ARK_GROUP_ID_PATTERN, "group_id")
                for group_id in group_ids
            ]
        if name is not None:
            asset_filter["Name"] = self._require_name(name)
        if statuses:
            normalized_statuses = [status.strip() for status in statuses]

            if any(status not in self.ASSET_STATUSES for status in normalized_statuses):
                raise ValueError("statuses包含不支持的素材状态")

            asset_filter["Statuses"] = normalized_statuses

        result = self._post_action(
            "ListAssets",
            {
                "Filter": asset_filter,
                "PageNumber": page_number,
                "PageSize": page_size,
                "ProjectName": self._resolve_project_name(project_name),
                "SortBy": "CreateTime",
                "SortOrder": "Desc",
            },
        )
        items = result.get("Items")
        total_count = result.get("TotalCount")
        resolved_page_number = result.get("PageNumber")
        resolved_page_size = result.get("PageSize")

        if (
            not isinstance(items, list)
            or not isinstance(total_count, int)
            or not isinstance(resolved_page_number, int)
            or not isinstance(resolved_page_size, int)
        ):
            raise ArkAssetApiError(
                "火山方舟素材列表响应结构不正确",
                error_code="ARK_ASSET_INVALID_RESPONSE",
            )

        return ArkAssetPage(
            items=tuple(self._parse_asset(item) for item in items),
            total_count=total_count,
            page_number=resolved_page_number,
            page_size=resolved_page_size,
        )
