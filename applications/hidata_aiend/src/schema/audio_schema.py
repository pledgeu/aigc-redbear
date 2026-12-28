from typing import (
    Any,
    Literal,
)
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class AudioGenerateRequest(BaseModel):
    """
    统一音频生成请求。

    当前主要支持：
    - 文本转语音
    - 指定音色合成
    - 参考音频复刻
    - 描述式音色设计

    该Schema属于平台协议，
    不是任何供应商的官方请求结构。
    """

    model_config = ConfigDict(extra="forbid")

    model: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="模型标识，推荐使用provider/model；唯一旧模型名仍兼容",
    )

    text: str = Field(
        ..., min_length=1, max_length=20000, description="需要合成为音频的文本"
    )

    music_mode: Literal["song", "instrumental"] = "song"
    lyrics: str | None = Field(default=None, max_length=5000)
    music_style: str | None = Field(default=None, max_length=1000)
    music_title: str | None = Field(default=None, max_length=100)
    vocal_gender: Literal["auto", "m", "f"] = "auto"
    client_request_id: str | None = Field(default=None, max_length=128)

    speaker: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description=("平台音色编码或供应商音色ID；为空时使用模型默认音色"),
    )

    reference_audio: str | None = Field(
        default=None,
        max_length=8192,
        description=("参考音频HTTP或HTTPS地址；用于声音复刻或音色参考"),
    )

    voice_prompt: str | None = Field(
        default=None,
        max_length=2000,
        description=("音色设计描述；例如年龄、性别、情绪和声音风格"),
    )

    language: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description=("目标语言编码；为空时由模型自动识别"),
    )

    emotion: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description=("目标情绪；具体支持值由Provider按模型校验"),
    )

    output_format: Literal[
        "mp3",
        "wav",
        "pcm",
        "ogg",
        "opus",
        "aac",
        "flac",
    ] = Field(default="mp3", description="输出音频格式")

    sample_rate: int | None = Field(
        default=None,
        ge=8000,
        le=192000,
        description=("音频采样率；为空时使用模型默认值"),
    )

    bit_rate: int | None = Field(
        default=None,
        ge=8000,
        le=512000,
        description=("音频比特率；为空时使用模型默认值"),
    )

    speed: float | None = Field(
        default=None,
        ge=0.25,
        le=4.0,
        description=("标准化语速倍率；1.0表示正常语速，由Provider转换为供应商参数"),
    )

    volume: float | None = Field(
        default=None,
        ge=0,
        le=2.0,
        description=("标准化音量倍率；1.0表示默认音量，由Provider转换为供应商参数"),
    )

    pitch: float | None = Field(
        default=None,
        ge=-12,
        le=12,
        description=("标准化音调偏移，单位为半音；由Provider转换为供应商参数"),
    )

    enable_subtitle: bool = Field(
        default=False, description="是否请求生成字幕或时间轴信息"
    )

    stream: Literal[False] = Field(
        default=False,
        description=("当前平台接口仅返回完整音频，暂不向backend提供流式响应"),
    )

    provider_options: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商特有参数")

    @field_validator(
        "model",
        "text",
    )
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        """
        清理并校验必填文本
        """
        value = value.strip()

        if not value:
            raise ValueError("字段内容不能为空")

        return value

    @field_validator("speaker", "voice_prompt", "language", "emotion", mode="before")
    @classmethod
    def validate_optional_text(cls, value: Any) -> str | None:
        """
        标准化可选文本字段
        """
        if value is None:
            return None

        if not isinstance(value, str):
            raise ValueError("可选文本字段必须是字符串")

        value = value.strip()

        return value or None

    @field_validator("reference_audio")
    @classmethod
    def validate_reference_audio(cls, value: str | None) -> str | None:
        """
        校验参考音频地址
        """
        if value is None:
            return None

        value = value.strip()

        if not value:
            return None

        parsed_url = urlparse(value)

        if (
            parsed_url.scheme
            not in {
                "http",
                "https",
            }
            or not parsed_url.netloc
        ):
            raise ValueError("reference_audio必须是有效的HTTP或HTTPS地址")

        return value


class AudioGenerateResponse(BaseModel):
    """
    统一音频生成响应。

    Provider必须将供应商最终响应
    转换成该结构。
    """

    model_config = ConfigDict(extra="forbid")

    provider_name: str = Field(
        ..., min_length=1, max_length=100, description="供应商编码"
    )

    provider_request_id: str | None = Field(
        default=None, max_length=200, description="供应商请求追踪ID"
    )

    provider_task_id: str | None = Field(
        default=None, max_length=200, description="供应商异步任务ID"
    )

    model: str = Field(
        ..., min_length=1, max_length=200, description="实际调用的供应商模型ID"
    )

    created: int = Field(default=0, ge=0, description="供应商响应创建时间")

    audios: list[dict[str, Any]] = Field(
        ..., min_length=1, max_length=16, description="标准化音频结果列表"
    )

    usage: (
        dict[
            str,
            Any,
        ]
        | None
    ) = Field(default=None, description="音频生成用量")

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商扩展响应信息")

    @model_validator(mode="after")
    def validate_audio_outputs(self) -> "AudioGenerateResponse":
        """
        每项音频结果必须包含URL或Base64内容
        """
        for audio in self.audios:
            if not isinstance(audio, dict):
                raise ValueError("音频结果必须是对象")

            url = audio.get("url")

            base64_content = audio.get("base64") or audio.get("b64_json")

            has_url = isinstance(url, str) and bool(url.strip())

            has_base64 = isinstance(base64_content, str) and bool(
                base64_content.strip()
            )

            if not has_url and not has_base64:
                raise ValueError("音频结果必须包含url或Base64内容")

            if has_url:
                parsed_url = urlparse(url.strip())

                if (
                    parsed_url.scheme
                    not in {
                        "http",
                        "https",
                    }
                    or not parsed_url.netloc
                ):
                    raise ValueError("音频结果url必须是有效的HTTP或HTTPS地址")

            output_format = audio.get("format")

            if output_format is not None and (
                not isinstance(output_format, str) or not output_format.strip()
            ):
                raise ValueError("音频结果format必须是非空字符串")

        return self
