from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

PORTRAIT_ASSET_ID_PATTERN = re.compile(r"^(?:asset|ast)-[A-Za-z0-9-]+$")
PORTRAIT_ASSET_GROUP_ID_PATTERN = re.compile(r"^(?:group-[A-Za-z0-9-]+|[1-9][0-9]*)$")


class PortraitAssetProviderError(Exception):
    """可安全传递给 AIEND 业务层的素材提供方异常。"""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "PORTRAIT_ASSET_PROVIDER_ERROR",
        status_code: int = 502,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.request_id = request_id


@dataclass(frozen=True, slots=True)
class PortraitAsset:
    id: str
    group_id: str
    name: str
    asset_type: str
    status: str
    project_name: str
    url: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    create_time: str | None = None
    update_time: str | None = None


@dataclass(frozen=True, slots=True)
class PortraitAssetPage:
    items: tuple[PortraitAsset, ...]
    total_count: int
    page_number: int
    page_size: int


class PortraitAssetProviderClient(Protocol):
    """所有虚拟人像素材提供方都必须实现的统一能力。"""

    def create_asset(
        self,
        *,
        group_id: str,
        source_url: str,
        name: str,
        asset_type: str = "Image",
        project_name: str | None = None,
    ) -> str: ...

    def get_asset(
        self,
        asset_id: str,
        *,
        project_name: str | None = None,
    ) -> PortraitAsset: ...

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
    ) -> PortraitAssetPage: ...
