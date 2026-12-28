from __future__ import annotations

from typing import Protocol
from urllib.parse import urlsplit

from ecloudsdkcore.config.config import Config
from ecloudsdkcore.exception.exceptions import ConnectTimeoutException, SdkException
from ecloudsdkcore.request.http_request import HttpRequest
from ecloudsdkmaas.v1.client import Client
from ecloudsdkmaas.v1.model import (
    CreateAssetBody,
    CreateAssetRequest,
    GetAssetPath,
    GetAssetRequest,
    ListAssetsBody,
    ListAssetsRequest,
)

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.portrait_assets.contracts import (
    PORTRAIT_ASSET_GROUP_ID_PATTERN,
    PORTRAIT_ASSET_ID_PATTERN,
    PortraitAsset,
    PortraitAssetPage,
    PortraitAssetProviderError,
)


class EcloudMaaSSdkClient(Protocol):
    """本适配器使用到的移动云官方 SDK 最小接口。"""

    def create_asset(self, request: CreateAssetRequest): ...

    def get_asset(self, request: GetAssetRequest): ...

    def list_assets(self, request: ListAssetsRequest): ...


class EcloudAssetApiClient:
    """移动云 MaaS OpenAPI 虚拟人像素材客户端。"""

    ASSET_TYPES = {"Image", "Video", "Audio"}
    COMMON_TO_ECLOUD_STATUS = {
        "Active": "ACTIVE",
        "Processing": "PROCESSING",
        "Failed": "FAILED",
    }
    ECLOUD_TO_COMMON_STATUS = {
        value: key for key, value in COMMON_TO_ECLOUD_STATUS.items()
    }

    def __init__(self, sdk_client: EcloudMaaSSdkClient) -> None:
        self.sdk_client = sdk_client

    @classmethod
    def from_credentials(
        cls,
        *,
        access_key: str,
        secret_key: str,
        pool_id: str | None = None,
    ) -> EcloudAssetApiClient:
        """使用移动云官方 AK/SK 创建独立 SDK 客户端。"""
        normalized_access_key = access_key.strip()
        normalized_secret_key = secret_key.strip()
        normalized_pool_id = (pool_id or "").strip() or None

        if not normalized_access_key or not normalized_secret_key:
            raise PortraitAssetProviderError(
                "移动云OpenAPI素材服务配置不完整",
                error_code="ECLOUD_ASSET_INVALID_CONFIG",
                status_code=500,
            )

        config = Config(
            access_key=normalized_access_key,
            secret_key=normalized_secret_key,
            pool_id=normalized_pool_id,
        )
        sdk_client = Client(config=config, http_request=HttpRequest())
        return cls(sdk_client)

    @classmethod
    def from_settings(cls) -> EcloudAssetApiClient:
        """从 AIEND 配置创建移动云官方 SDK 客户端。"""
        return cls.from_credentials(
            access_key=getattr(settings, "ECLOUD_ACCESS_KEY_ID", None) or "",
            secret_key=getattr(settings, "ECLOUD_SECRET_KEY", None) or "",
            pool_id=getattr(settings, "ECLOUD_POOL_ID", None),
        )

    @staticmethod
    def _require_identifier(value: str, *, group: bool, field_name: str) -> str:
        normalized = value.strip()
        pattern = (
            PORTRAIT_ASSET_GROUP_ID_PATTERN if group else PORTRAIT_ASSET_ID_PATTERN
        )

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

        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("素材URL必须是公网可访问的HTTP或HTTPS地址")
        if parsed_url.username or parsed_url.password:
            raise ValueError("素材URL不能包含用户名或密码")

        return normalized

    @staticmethod
    def _raise_sdk_error(exc: SdkException) -> None:
        status_code = 504 if isinstance(exc, ConnectTimeoutException) else 502
        raise PortraitAssetProviderError(
            "移动云OpenAPI素材服务调用失败",
            error_code=f"ECLOUD_ASSET_{exc.error_type.upper()}",
            status_code=status_code,
        ) from exc

    @staticmethod
    def _require_success(response) -> None:
        state = getattr(response, "state", None)

        if state == "OK":
            return

        error_code = getattr(response, "error_code", None)
        request_id = getattr(response, "request_id", None)
        raise PortraitAssetProviderError(
            "移动云OpenAPI素材服务请求失败",
            error_code=(
                error_code
                if isinstance(error_code, str) and error_code
                else "ECLOUD_ASSET_API_ERROR"
            ),
            request_id=(request_id if isinstance(request_id, str) else None),
        )

    @classmethod
    def _parse_asset(
        cls,
        data,
        *,
        project_name: str | None,
    ) -> PortraitAsset:
        asset_id = getattr(data, "asset_id", None)
        group_id = getattr(data, "group_id", None)
        name = getattr(data, "asset_name", None)
        asset_type = getattr(data, "asset_type", None)
        status = getattr(data, "status", None)

        if not all(
            isinstance(value, str)
            for value in (asset_id, group_id, name, asset_type, status)
        ):
            raise PortraitAssetProviderError(
                "移动云OpenAPI素材信息缺少必要字段",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )
        if not PORTRAIT_ASSET_ID_PATTERN.fullmatch(asset_id):
            raise PortraitAssetProviderError(
                "移动云OpenAPI返回的素材ID格式不正确",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )
        if not PORTRAIT_ASSET_GROUP_ID_PATTERN.fullmatch(group_id):
            raise PortraitAssetProviderError(
                "移动云OpenAPI返回的素材组ID格式不正确",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )
        if asset_type not in cls.ASSET_TYPES:
            raise PortraitAssetProviderError(
                "移动云OpenAPI返回的素材类型不正确",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )
        if status not in cls.ECLOUD_TO_COMMON_STATUS:
            raise PortraitAssetProviderError(
                "移动云OpenAPI返回的素材状态不正确",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )

        asset_url = getattr(data, "asset_url", None)
        error_message = getattr(data, "error_message", None)
        created_time = getattr(data, "created_time", None)
        updated_time = getattr(data, "updated_time", None)

        return PortraitAsset(
            id=asset_id,
            group_id=group_id,
            name=name,
            asset_type=asset_type,
            status=cls.ECLOUD_TO_COMMON_STATUS[status],
            project_name=project_name or "",
            url=asset_url if isinstance(asset_url, str) else None,
            error_message=(error_message if isinstance(error_message, str) else None),
            create_time=(created_time if isinstance(created_time, str) else None),
            update_time=(updated_time if isinstance(updated_time, str) else None),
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
        """通过公网 URL 异步创建移动云素材。"""
        del project_name
        normalized_asset_type = asset_type.strip()

        if normalized_asset_type not in self.ASSET_TYPES:
            raise ValueError("asset_type必须是Image、Video或Audio")

        request = CreateAssetRequest(
            create_asset_body=CreateAssetBody(
                group_id=self._require_identifier(
                    group_id,
                    group=True,
                    field_name="group_id",
                ),
                asset_name=self._require_name(name),
                asset_url=self._require_public_url(source_url),
                asset_type=normalized_asset_type,
            )
        )

        try:
            response = self.sdk_client.create_asset(request)
        except SdkException as exc:
            self._raise_sdk_error(exc)

        self._require_success(response)
        asset_id = getattr(response, "body", None)

        if not isinstance(asset_id, str) or not PORTRAIT_ASSET_ID_PATTERN.fullmatch(
            asset_id
        ):
            raise PortraitAssetProviderError(
                "移动云OpenAPI创建素材后未返回有效Asset ID",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )

        return asset_id

    def get_asset(
        self,
        asset_id: str,
        *,
        project_name: str | None = None,
    ) -> PortraitAsset:
        """查询移动云素材的异步处理状态。"""
        request = GetAssetRequest(
            get_asset_path=GetAssetPath(
                asset_id=self._require_identifier(
                    asset_id,
                    group=False,
                    field_name="asset_id",
                )
            )
        )

        try:
            response = self.sdk_client.get_asset(request)
        except SdkException as exc:
            self._raise_sdk_error(exc)

        self._require_success(response)
        return self._parse_asset(response.body, project_name=project_name)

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
        """查询移动云虚拟人像素材列表。"""
        if page_number < 1:
            raise ValueError("page_number不能小于1")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size必须在1到100之间")
        if group_type != "AIGC":
            raise ValueError("移动云虚拟人像素材查询只支持AIGC组")

        normalized_group_ids = [
            self._require_identifier(item, group=True, field_name="group_id")
            for item in (group_ids or [])
        ]
        normalized_name = self._require_name(name) if name is not None else None
        normalized_statuses = [status.strip() for status in (statuses or [])]

        if any(
            status not in self.COMMON_TO_ECLOUD_STATUS for status in normalized_statuses
        ):
            raise ValueError("statuses包含不支持的素材状态")

        request = ListAssetsRequest(
            list_assets_body=ListAssetsBody(
                group_type=group_type,
                page_no=page_number,
                group_ids=normalized_group_ids or None,
                page_size=page_size,
                asset_name=normalized_name,
                statuses=(
                    [self.COMMON_TO_ECLOUD_STATUS[item] for item in normalized_statuses]
                    or None
                ),
            )
        )

        try:
            response = self.sdk_client.list_assets(request)
        except SdkException as exc:
            self._raise_sdk_error(exc)

        self._require_success(response)
        body = getattr(response, "body", None)
        items = getattr(body, "data", None)
        total = getattr(body, "total", None)

        if not isinstance(items, list) or not isinstance(total, int):
            raise PortraitAssetProviderError(
                "移动云OpenAPI素材列表响应结构不正确",
                error_code="ECLOUD_ASSET_INVALID_RESPONSE",
            )

        return PortraitAssetPage(
            items=tuple(
                self._parse_asset(item, project_name=project_name) for item in items
            ),
            total_count=total,
            page_number=page_number,
            page_size=page_size,
        )
