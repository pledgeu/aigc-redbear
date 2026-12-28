from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CanvasUploadIssueSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=3, max_length=128)
    content_length: int = Field(ge=1, le=200 * 1024 * 1024)
    canvas_id: str | None = Field(default=None, max_length=64)
    node_id: str | None = Field(default=None, max_length=128)
    node_type: str | None = Field(default=None, max_length=32)

    @field_validator("content_type")
    @classmethod
    def validate_media_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized.startswith(("image/", "video/", "audio/")):
            raise ValueError("Canvas 仅允许图片、视频或音频素材")
        return normalized


class CanvasUploadConfirmSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_token: str = Field(min_length=20, max_length=4096)


class CanvasUploadSessionSchema(BaseModel):
    mode: Literal["mock", "production"]
    transfer: Literal["browser-direct-to-oss"]
    method: Literal["PUT"]
    upload_url: str
    object_key: str
    upload_token: str
    expires_in: int
    required_headers: dict[str, str]
    application_server_file_bytes: Literal[0] = 0


class CanvasUploadResultSchema(BaseModel):
    url: str
    key: str
    file_id: Literal[0] = 0
    media_type: Literal["image", "video", "audio"]
    content_type: str
    filename: str
    size: int
    application_server_file_bytes: Literal[0] = 0
