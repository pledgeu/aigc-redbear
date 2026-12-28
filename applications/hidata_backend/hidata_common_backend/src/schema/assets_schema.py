from datetime import datetime
from typing import (
    Any,
    Literal,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

AssetType = Literal[
    "image",
    "video",
    "audio",
    "text",
    "document",
]

AssetVisibility = Literal[
    "private",
    "public",
]

AssetStatus = Literal[
    1,
    2,
]


class AssetUpdateSchema(BaseModel):
    """
    修改用户作品信息请求。

    title和description允许传null进行清空；
    visibility不允许传null。
    """

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200, description="作品标题")

    description: str | None = Field(
        default=None, max_length=5000, description="作品描述"
    )

    visibility: AssetVisibility | None = Field(default=None, description="作品可见性")

    @field_validator(
        "title",
        "description",
    )
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        """
        清理可选文本字段
        """
        if value is None:
            return None

        value = value.strip()

        return value or None

    @model_validator(mode="after")
    def validate_update_fields(self):
        """
        至少提供一个需要修改的字段
        """
        if not self.model_fields_set:
            raise ValueError("至少提供一个需要修改的字段")

        if "visibility" in self.model_fields_set and self.visibility is None:
            raise ValueError("visibility不能为null")

        return self


class AssetFileResponseSchema(BaseModel):
    """
    作品关联文件公开信息
    """

    model_config = ConfigDict(from_attributes=True)

    id: int

    file_name: str

    original_name: str | None = None

    file_type: str | None = None

    mime_type: str | None = None

    file_ext: str | None = None

    file_size: int | None = None

    public_url: str | None = None

    metadata: dict[str, Any] = Field(default_factory=dict)

    created_at: datetime


class AssetBaseResponseSchema(BaseModel):
    """
    用户作品公共响应字段
    """

    id: int

    task_id: str | None = None

    output_id: int | None = None

    asset_type: AssetType

    title: str | None = None

    visibility: AssetVisibility

    status: AssetStatus

    file: AssetFileResponseSchema | None = None

    created_at: datetime

    updated_at: datetime


class AssetListItemSchema(AssetBaseResponseSchema):
    """
    用户作品列表项
    """

    content_preview: str | None = Field(default=None, description="文本作品内容预览")


class AssetPageResponseSchema(BaseModel):
    """
    用户作品分页响应
    """

    items: list[AssetListItemSchema]

    total: int

    offset: int

    limit: int


class AssetDetailResponseSchema(AssetBaseResponseSchema):
    """
    用户作品详情响应
    """

    description: str | None = None

    content: str | None = Field(default=None, description="文本作品完整内容")

    metadata: dict[str, Any] = Field(default_factory=dict)


class AssetFolderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("文件夹名称不能为空")
        return value


class AssetLibraryBatchRequest(BaseModel):
    """Library selections identify File rows, never UserAsset primary keys."""
    model_config = ConfigDict(extra="forbid")
    file_ids: list[int] = Field(min_length=1, max_length=100)
    action: Literal["rename", "move", "favorite", "unfavorite", "archive", "restore"]
    name: str = Field(default="", max_length=200)
    folder_id: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def validate_action(self):
        self.file_ids = list(dict.fromkeys(self.file_ids))
        if any(value <= 0 for value in self.file_ids):
            raise ValueError("文件 ID 无效")
        self.name = self.name.strip()
        if self.action == "rename" and (len(self.file_ids) != 1 or not self.name):
            raise ValueError("重命名需要选择一个文件并提供名称")
        return self
