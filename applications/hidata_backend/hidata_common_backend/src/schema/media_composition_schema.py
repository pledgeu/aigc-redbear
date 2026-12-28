from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from urllib.parse import urlsplit

class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

def validate_media_url(value):
    value = str(value).strip()
    parsed = urlsplit(value)
    if value.startswith("/api/upload/content/") or (parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password):
        return value
    raise ValueError("媒体地址无效")

class CanvasMergeVideosRequest(StrictRequestModel):
    video_urls: list[str] = Field(min_length=2, max_length=30)
    source_node_ids: list[str] = Field(default_factory=list, max_length=30)
    ratio: Literal["9:16", "16:9", "21:9", "3:4", "4:3", "1:1"] = "16:9"

    @field_validator("video_urls")
    @classmethod
    def validate_video_urls(cls, values: list[str]) -> list[str]:
        checked = [validate_media_url(value) for value in values]
        # Preserve order and repeated clips. Reusing the same source more than
        # once is a valid editing operation (for example A-B-A).
        return [value for value in checked if value is not None]

class CanvasTimelineClipRequest(StrictRequestModel):
    id: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=4096)
    source_node_id: str | None = Field(default=None, max_length=128)
    trim_start: float = Field(default=0, ge=0, le=21600)
    trim_end: float = Field(gt=0, le=21600)
    speed: float = Field(default=1, ge=0.5, le=2)
    volume: float = Field(default=1, ge=0, le=2)
    brightness: float = Field(default=0, ge=-1, le=1)
    contrast: float = Field(default=1, ge=0, le=3)
    saturation: float = Field(default=1, ge=0, le=3)
    fade_in: float = Field(default=0, ge=0, le=30)
    fade_out: float = Field(default=0, ge=0, le=30)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return str(validate_media_url(value))

    @model_validator(mode="after")
    def validate_trim_range(self) -> "CanvasTimelineClipRequest":
        if self.trim_end <= self.trim_start:
            raise ValueError("片段结束时间必须晚于开始时间")
        return self

class CanvasTimelineAudioRequest(StrictRequestModel):
    id: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=4096)
    start: float = Field(default=0, ge=0, le=21600)
    trim_start: float = Field(default=0, ge=0, le=21600)
    duration: float = Field(gt=0, le=21600)
    volume: float = Field(default=0.7, ge=0, le=2)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return str(validate_media_url(value))

class CanvasTimelineTextRequest(StrictRequestModel):
    id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=500)
    start: float = Field(default=0, ge=0, le=21600)
    end: float = Field(gt=0, le=21600)
    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.82, ge=0, le=1)
    font_size: int = Field(default=42, ge=12, le=160)
    color: str = Field(default="#ffffff", pattern=r"^#[0-9a-fA-F]{6}$")

    @model_validator(mode="after")
    def validate_time_range(self) -> "CanvasTimelineTextRequest":
        if self.end <= self.start:
            raise ValueError("文字结束时间必须晚于开始时间")
        return self

class CanvasRenderTimelineRequest(StrictRequestModel):
    clips: list[CanvasTimelineClipRequest] = Field(min_length=1, max_length=50)
    audio_tracks: list[CanvasTimelineAudioRequest] = Field(default_factory=list, max_length=12)
    text_overlays: list[CanvasTimelineTextRequest] = Field(default_factory=list, max_length=50)
    ratio: Literal["9:16", "16:9", "21:9", "3:4", "4:3", "1:1"] = "16:9"
    resolution_mode: Literal["source", "preset"] = "source"
    fps: Literal[24, 25, 30, 50, 60] = 30
    quality: Literal["standard", "high"] = "high"
    title: str = Field(default="Canvas 剪辑导出", min_length=1, max_length=128)
