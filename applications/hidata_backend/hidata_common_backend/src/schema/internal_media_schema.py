from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class InternalMediaResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(ge=1)
    file_ids: list[int] = Field(min_length=1, max_length=20)
    purpose: Literal["ai_reference", "video_composition"] = "ai_reference"
    mock: bool = False


class InternalMediaItem(BaseModel):
    id: int
    file_type: str
    mime_type: str
    file_ext: str
    file_size: int
    public_url: str
    checksum: str | None = None


class InternalMediaResolveResponse(BaseModel):
    items: list[InternalMediaItem]
    mode: str
