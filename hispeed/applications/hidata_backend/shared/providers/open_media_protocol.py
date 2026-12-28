"""Versioned contract for administrator-configured async media connections."""
import json
import re
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from .open_image_protocol import valid_base_url

PROVIDER = "open_media_v1"
PROTOCOL: Final = "wavespeed_v3"
# Set only after matching the accepted task ID and a terminal supplier response.
TERMINAL_FAILURE_CODE = "OPEN_MEDIA_TASK_FAILED"
MediaTask = Literal["text_to_audio", "text_to_video", "image_to_video", "text_to_image", "image_to_image", "video_to_video", "text_to_text"]
FIELD = r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$"
TOKEN6688_MUSIC_FIELDS = {"music_mode": "mode", "lyrics": "lyrics", "music_style": "style",
                         "music_title": "title", "vocal_gender": "vocal_gender", "duration": "duration"}


class MediaConnectionSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol: Literal["wavespeed_v3", "token6688_v1", "token6688_runtime_v1"] = PROTOCOL
    task_type: MediaTask
    base_url: str = Field(max_length=1024)
    upstream_model: str = Field(min_length=1, max_length=180)
    prompt_field: str = Field(default="prompt", pattern=FIELD)
    image_field: str = Field(default="image", pattern=FIELD)
    parameter_map: dict[str, str] = Field(default_factory=dict, max_length=40)
    lane_id: str = Field(default="", max_length=160, pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.@:-]{0,159})?$")
    secret_ref: str | None = Field(default=None, pattern=r"^HIDATA_OPEN_MEDIA_KEY_[A-Z0-9_]{1,96}$")
    encrypted_key: SecretStr | None = Field(default=None, max_length=8192)
    catalog: dict = Field(default_factory=dict)

    _url = field_validator("base_url")(valid_base_url)

    @field_validator("upstream_model")
    @classmethod
    def model_path(cls, value):
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_./-]{0,179}", value) or any(part in {"", ".", ".."} for part in value.split("/")):
            raise ValueError("上游模型 ID 必须是模型路径，不能包含 URL 或路径跳转")
        return value

    @model_validator(mode="after")
    def configuration(self):
        if bool(self.secret_ref) == bool(self.encrypted_key):
            raise ValueError("仅能指定一种供应商凭据")
        if self.protocol == "token6688_runtime_v1":
            if self.catalog.get("task_type") != self.task_type or self.catalog.get("name") != self.upstream_model:
                raise ValueError("运行时能力卡与模型或任务类型不符")
            if self.parameter_map != self.catalog.get("parameter_map"):
                raise ValueError("运行时映射须来自已导入能力卡")
            if len(json.dumps(self.catalog)) > 500000:
                raise ValueError("运行时能力卡过大")
        elif self.catalog:
            raise ValueError("此协议不接受运行时能力卡")
        if self.protocol == "token6688_v1":
            if self.task_type != "text_to_audio" or self.upstream_model not in {"music", "sn-music"}:
                raise ValueError("Token6688 当前动态连接仅支持音乐生成")
            if self.prompt_field != "prompt" or any(TOKEN6688_MUSIC_FIELDS.get(key) != value for key, value in self.parameter_map.items()):
                raise ValueError("Token6688 音乐字段映射无效")
        elif self.lane_id:
            raise ValueError("此协议不支持指定渠道")
        if any(not re.fullmatch(FIELD, key) or not re.fullmatch(FIELD, value) for key, value in self.parameter_map.items()):
            raise ValueError("字段映射只支持 JSON 顶层字段名")
        targets = [self.prompt_field, *self.parameter_map.values()]
        if self.task_type == "image_to_video":
            targets.append(self.image_field)
        if len(targets) != len(set(targets)) or set(targets) & {"model", "api_key", "authorization", "webhook", "callback_url", "enable_sync_mode"}:
            raise ValueError("字段映射重复或覆盖受保护字段")
        return self
