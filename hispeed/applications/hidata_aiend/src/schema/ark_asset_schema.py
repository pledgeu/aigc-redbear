from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

AssetProviderCode = Literal["volcengine", "oasis", "ecloud", "rayix"]


class ArkAssetCreateRequest(BaseModel):
    """创建虚拟人像图片素材的 AIEND 内部请求。"""

    model_config = ConfigDict(extra="forbid")

    provider_code: AssetProviderCode = Field(
        default="volcengine",
        description=(
            "素材服务提供方；volcengine为火山直连，oasis为OasisAPI，"
            "ecloud为移动云MaaS OpenAPI直连"
        ),
    )

    group_id: str = Field(
        ...,
        pattern=r"^(?:group-[A-Za-z0-9-]+|[1-9][0-9]*)$",
        max_length=100,
        description="对应素材提供方的虚拟人像资产组ID",
    )
    source_url: str = Field(
        ...,
        max_length=8192,
        description="素材提供方可访问的OSS公网HTTPS地址",
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="用于远端恢复与对账的稳定素材名称",
    )
    project_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="火山引擎项目名；移动云和OasisAPI不会将其发送到远端",
    )

    @field_validator("group_id", "name", "project_name")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None

        normalized = value.strip()

        if not normalized:
            raise ValueError("字段内容不能为空")

        return normalized

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        normalized = value.strip()
        parsed_url = urlsplit(normalized)

        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise ValueError("source_url必须是公共可访问的HTTPS地址")

        if parsed_url.username or parsed_url.password:
            raise ValueError("source_url不能包含用户名或密码")

        return normalized


class ArkAssetCreateResponse(BaseModel):
    """素材提供方受理异步素材创建后的响应。"""

    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(..., pattern=r"^(?:asset|ast)-[A-Za-z0-9-]+$", max_length=100)
    status: Literal["Processing"] = "Processing"


class ArkAssetDetailResponse(BaseModel):
    """远端素材预处理状态。"""

    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(..., pattern=r"^(?:asset|ast)-[A-Za-z0-9-]+$", max_length=100)
    group_id: str = Field(..., pattern=r"^(?:group-[A-Za-z0-9-]+|[1-9][0-9]*)$", max_length=100)
    name: str = Field(..., min_length=1, max_length=64)
    asset_type: Literal["Image", "Video", "Audio"]
    status: Literal["Active", "Processing", "Failed"]
    project_name: str = Field(default="", max_length=128)
    error_code: str | None = Field(default=None, max_length=100)
    error_message: str | None = None
    create_time: str | None = None
    update_time: str | None = None


class ArkAssetSearchRequest(BaseModel):
    """按资产组和稳定素材名称进行精确恢复查询。"""

    model_config = ConfigDict(extra="forbid")

    provider_code: AssetProviderCode = Field(default="volcengine")

    group_id: str = Field(
        ...,
        pattern=r"^(?:group-[A-Za-z0-9-]+|[1-9][0-9]*)$",
        max_length=100,
    )
    name: str = Field(..., min_length=1, max_length=64)
    project_name: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("group_id", "name", "project_name")
    @classmethod
    def normalize_search_text(cls, value: str | None) -> str | None:
        if value is None:
            return None

        normalized = value.strip()

        if not normalized:
            raise ValueError("字段内容不能为空")

        return normalized


class ArkAssetSearchResponse(BaseModel):
    """稳定素材名称精确查询结果。"""

    model_config = ConfigDict(extra="forbid")

    items: list[ArkAssetDetailResponse]
    total_count: int = Field(..., ge=0)
