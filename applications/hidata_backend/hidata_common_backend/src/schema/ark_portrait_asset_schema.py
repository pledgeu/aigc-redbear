from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PortraitAssetProviderCode = Literal["volcengine", "oasis", "ecloud", "rayix"]


class ArkPortraitAssetUploadResponse(BaseModel):
    """用户上传人像素材后返回的受理结果。"""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(..., ge=1, description="人像素材记录ID")
    provider_code: PortraitAssetProviderCode
    file_id: int = Field(..., ge=1, description="用户文件ID")
    asset_id: str = Field(
        ...,
        pattern=r"^(?:asset|ast)-[A-Za-z0-9-]+$",
        max_length=100,
        description="远端素材ID",
    )
    group_id: str = Field(
        ...,
        pattern=r"^(?:group-[A-Za-z0-9-]+|[1-9][0-9]*)$",
        max_length=100,
        description="远端虚拟人像资产组ID",
    )
    display_name: str = Field(..., min_length=1, max_length=100)
    status: Literal["PROCESSING"]


class ArkPortraitAssetResponse(BaseModel):
    """当前用户可见的人像素材状态。"""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(..., ge=1)
    provider_code: PortraitAssetProviderCode
    file_id: int = Field(..., ge=1)
    asset_id: str | None = Field(
        default=None,
        pattern=r"^(?:asset|ast)-[A-Za-z0-9-]+$",
        max_length=100,
    )
    group_id: str = Field(..., pattern=r"^(?:group-[A-Za-z0-9-]+|[1-9][0-9]*)$", max_length=100)
    display_name: str = Field(..., min_length=1, max_length=100)
    status: Literal[
        "PENDING",
        "UPLOADING",
        "PROCESSING",
        "ACTIVE",
        "FAILED",
        "DELETING",
        "DELETED",
    ]
    source_url: str | None = None
    error_code: str | None = Field(default=None, max_length=100)
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class ArkPortraitAssetPageResponse(BaseModel):
    """当前用户的人像素材分页列表。"""

    model_config = ConfigDict(extra="forbid")

    items: list[ArkPortraitAssetResponse]
    total: int = Field(..., ge=0)
    offset: int = Field(..., ge=0)
    limit: int = Field(..., ge=1, le=100)
