from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from applications.hidata_aiend.src.provider.oasis.oas_client import (
    OasClient,
    oas_client,
)
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PORTRAIT_ASSET_GROUP_ID_PATTERN as ARK_GROUP_ID_PATTERN,
    PORTRAIT_ASSET_ID_PATTERN as ARK_ASSET_ID_PATTERN,
    PortraitAsset as ArkAsset,
    PortraitAssetPage as ArkAssetPage,
    PortraitAssetProviderError as ArkAssetApiError,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class OasAssetApiClient:
    """OasisAPI 豆包素材资源客户端。"""

    CREATE_PATH = "/volcengine/ark/assets/CreateAsset"
    DETAIL_PATH = "/volcengine/ark/assets/GetAsset"
    LIST_PATH = "/volcengine/ark/assets/ListAssets"
    ASSET_TYPES = {"Image", "Video", "Audio"}
    ASSET_STATUSES = {"Active", "Processing", "Failed"}

    def __init__(self, client: OasClient | None = None) -> None:
        self.client = client or oas_client

    @staticmethod
    def _require_identifier(
        value: str,
        pattern: re.Pattern[str],
        field_name: str,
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

    @staticmethod
    def _extract_result(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ArkAssetApiError(
                "OasisAPI素材服务返回了无效响应",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )

        for key in ("Result", "data"):
            nested = payload.get(key)

            if isinstance(nested, dict):
                return nested

        return payload

    def _request(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response_data = self.client.request("POST", path, json=payload)
        except BusinessException as exc:
            raise ArkAssetApiError(
                exc.message,
                error_code=f"OASIS_ASSET_HTTP_{exc.status_code}",
                status_code=exc.status_code,
            ) from exc
        except RuntimeError as exc:
            raise ArkAssetApiError(
                "OasisAPI素材服务配置不完整",
                error_code="OASIS_ASSET_INVALID_CONFIG",
                status_code=500,
            ) from exc

        result = self._extract_result(response_data)

        if isinstance(result.get("error"), dict):
            raise ArkAssetApiError(
                "OasisAPI素材服务请求失败",
                error_code="OASIS_ASSET_API_ERROR",
            )

        return result

    @classmethod
    def _parse_asset(
        cls,
        data: Any,
        *,
        project_name: str | None,
    ) -> ArkAsset:
        if not isinstance(data, dict):
            raise ArkAssetApiError(
                "OasisAPI素材信息结构不正确",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )

        required_fields = ("Id", "GroupId", "Name", "Status")

        if any(not isinstance(data.get(field), str) for field in required_fields):
            raise ArkAssetApiError(
                "OasisAPI素材信息缺少必要字段",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )

        if not ARK_ASSET_ID_PATTERN.fullmatch(data["Id"]):
            raise ArkAssetApiError(
                "OasisAPI返回的素材ID格式不正确",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )
        if not ARK_GROUP_ID_PATTERN.fullmatch(data["GroupId"]):
            raise ArkAssetApiError(
                "OasisAPI返回的资源分组ID格式不正确",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )
        # Oasis accepts AssetType when creating an asset, but omits it from
        # GetAsset and ListAssets responses. This client is used by the
        # portrait-image workflow, so a missing value represents Image.
        asset_type = data.get("AssetType", "Image")

        if asset_type not in cls.ASSET_TYPES:
            raise ArkAssetApiError(
                "OasisAPI返回的素材类型不正确",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )
        if data["Status"] not in cls.ASSET_STATUSES:
            raise ArkAssetApiError(
                "OasisAPI返回的素材状态不正确",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )

        remote_error = data.get("Error")
        remote_error = remote_error if isinstance(remote_error, dict) else {}
        resolved_project_name = data.get("ProjectName")

        return ArkAsset(
            id=data["Id"],
            group_id=data["GroupId"],
            name=data["Name"],
            asset_type=asset_type,
            status=data["Status"],
            project_name=(
                resolved_project_name
                if isinstance(resolved_project_name, str)
                else (project_name or "")
            ),
            url=data.get("URL") if isinstance(data.get("URL"), str) else None,
            error_code=(
                remote_error.get("Code")
                if isinstance(remote_error.get("Code"), str)
                else None
            ),
            error_message=(
                remote_error.get("Message")
                if isinstance(remote_error.get("Message"), str)
                else None
            ),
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
        """通过公网 URL 异步提交一个素材。"""
        del project_name
        normalized_asset_type = asset_type.strip()

        if normalized_asset_type not in self.ASSET_TYPES:
            raise ValueError("asset_type必须是Image、Video或Audio")

        result = self._request(
            self.CREATE_PATH,
            {
                "GroupId": self._require_identifier(
                    group_id,
                    ARK_GROUP_ID_PATTERN,
                    "group_id",
                ),
                "Name": self._require_name(name),
                "URL": self._require_public_url(source_url),
                "AssetType": normalized_asset_type,
            },
        )
        asset_id = result.get("Id")

        if not isinstance(asset_id, str) or not ARK_ASSET_ID_PATTERN.fullmatch(
            asset_id
        ):
            raise ArkAssetApiError(
                "OasisAPI创建素材后未返回有效Asset ID",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )

        return asset_id

    def get_asset(
        self,
        asset_id: str,
        *,
        project_name: str | None = None,
    ) -> ArkAsset:
        """查询指定素材的详情和审核状态。"""
        result = self._request(
            self.DETAIL_PATH,
            {
                "Id": self._require_identifier(
                    asset_id,
                    ARK_ASSET_ID_PATTERN,
                    "asset_id",
                )
            },
        )

        return self._parse_asset(result, project_name=project_name)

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
        """按 OasisAPI 支持的单值条件查询素材列表。"""
        if page_number < 1:
            raise ValueError("page_number不能小于1")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size必须在1到100之间")
        if group_type != "AIGC":
            raise ValueError("OasisAPI当前只支持AIGC资源分组")
        if group_ids and len(group_ids) > 1:
            raise ValueError("OasisAPI单次只能查询一个资源分组")

        asset_filter: dict[str, Any] = {}

        if group_ids:
            asset_filter["GroupId"] = self._require_identifier(
                group_ids[0],
                ARK_GROUP_ID_PATTERN,
                "group_id",
            )
        if name is not None:
            asset_filter["Name"] = self._require_name(name)

        normalized_statuses: list[str] = []

        if statuses:
            normalized_statuses = [status.strip() for status in statuses]

            if any(status not in self.ASSET_STATUSES for status in normalized_statuses):
                raise ValueError("statuses包含不支持的素材状态")
            if len(normalized_statuses) == 1:
                asset_filter["Status"] = normalized_statuses[0]

        result = self._request(
            self.LIST_PATH,
            {
                "Filter": asset_filter,
                "PageNumber": page_number,
                "PageSize": page_size,
            },
        )
        items = result.get("Items")

        if not isinstance(items, list):
            raise ArkAssetApiError(
                "OasisAPI素材列表响应结构不正确",
                error_code="OASIS_ASSET_INVALID_RESPONSE",
            )

        parsed_items = tuple(
            self._parse_asset(item, project_name=project_name) for item in items
        )

        if normalized_statuses:
            parsed_items = tuple(
                item for item in parsed_items if item.status in normalized_statuses
            )

        total_count = result.get("TotalCount")
        resolved_page_number = result.get("PageNumber")
        resolved_page_size = result.get("PageSize")

        return ArkAssetPage(
            items=parsed_items,
            total_count=(
                total_count
                if isinstance(total_count, int) and not normalized_statuses
                else len(parsed_items)
            ),
            page_number=(
                resolved_page_number
                if isinstance(resolved_page_number, int)
                else page_number
            ),
            page_size=(
                resolved_page_size if isinstance(resolved_page_size, int) else page_size
            ),
        )
