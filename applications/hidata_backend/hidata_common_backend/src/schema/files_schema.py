from datetime import datetime
from typing import Any

from pydantic import BaseModel


class FileResponseSchema(BaseModel):
    """
    用户文件公开信息响应
    """

    id: int

    file_name: str

    original_name: str | None = None

    file_type: str | None = None

    mime_type: str | None = None

    file_ext: str | None = None

    file_size: int | None = None

    storage_type: str

    public_url: str | None = None

    checksum: str | None = None

    metadata: dict[str, Any]

    created_at: datetime

    class Config:
        from_attributes = True


class FilePageResponseSchema(BaseModel):
    """
    用户文件分页响应
    """

    items: list[FileResponseSchema]

    total: int

    offset: int

    limit: int
