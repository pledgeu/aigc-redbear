import re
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


class VideoImage(BaseModel):
    """
    统一视频图片素材。

    role表示图片在视频生成任务中的用途，
    具体角色组合限制由Provider按模型校验。
    """

    model_config = ConfigDict(extra="forbid")

    url: str = Field(
        ...,
        min_length=1,
        max_length=8192,
        description="图片HTTP/HTTPS地址或已授权人像素材asset://地址",
    )

    role: Literal[
        "reference_image",
        "first_frame",
        "last_frame",
    ] = Field(default="reference_image", description=("图片用途：参考图、首帧或尾帧"))

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        """
        校验图片地址
        """
        value = value.strip()

        if not value:
            raise ValueError("图片地址不能为空")

        if value.startswith("asset://"):
            if not re.fullmatch(r"asset://(?:asset|ast)-[A-Za-z0-9-]+", value):
                raise ValueError("已授权人像素材地址格式必须为asset://<asset_id>")

            return value

        parsed_url = urlparse(value)

        if (
            parsed_url.scheme
            not in {
                "http",
                "https",
            }
            or not parsed_url.netloc
        ):
            raise ValueError("图片地址必须是有效的HTTP/HTTPS或asset://地址")

        return value



class VideoGenerateRequest(BaseModel):
    """
    统一视频生成请求。

    同时支持：
    - 文生视频
    - 首帧生视频
    - 首尾帧生视频
    - 多图参考生视频
    - 视频参考或视频编辑
    - 音频参考生视频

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

    prompt: str = Field(
        ..., min_length=1, max_length=20000, description="视频生成或编辑提示词"
    )

    negative_prompt: str | None = Field(
        default=None, max_length=5000, description="反向提示词"
    )

    images: list[VideoImage] = Field(
        default_factory=list,
        max_length=50,
        description=("图片素材列表；具体数量和角色组合由Provider按模型校验"),
    )

    videos: list[str] = Field(
        default_factory=list,
        max_length=50,
        description=("参考视频或待编辑视频URL列表；具体数量由Provider按模型校验"),
    )

    audios: list[str] = Field(
        default_factory=list,
        max_length=50,
        description=("参考音频URL列表；具体数量由Provider按模型校验"),
    )

    resolution: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description=("目标视频分辨率，例如720p、1080p；为空时使用具体模型默认值"),
    )

    ratio: str | None = Field(
        default=None,
        min_length=3,
        max_length=20,
        description=("目标视频宽高比；为空时使用模型默认值"),
    )

    duration: int | None = Field(
        default=None,
        ge=-1,
        le=60,
        description=("目标视频时长，单位为秒；具体范围由Provider按模型校验"),
    )

    fps: int | None = Field(
        default=None,
        ge=1,
        le=120,
        description=("目标视频帧率；具体支持情况由Provider按模型校验"),
    )

    seed: int | None = Field(
        default=None,
        ge=-1,
        le=2147483647,
        description=("随机种子；为空时由供应商随机生成"),
    )

    guidance_scale: float | None = Field(
        default=None,
        ge=0,
        le=20,
        description=("提示词遵循强度；具体有效范围由Provider校验"),
    )

    generate_audio: bool | None = Field(
        default=None, description=("是否生成视频原生音频；为空时使用模型默认行为")
    )

    watermark: bool | None = Field(
        default=None, description=("是否添加供应商水印；为空时使用模型默认行为")
    )

    return_last_frame: bool | None = Field(
        default=None,
        description=("是否返回实际生成视频的尾帧图片；为空时使用模型默认行为"),
    )

    provider_options: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商特有参数")

    @field_validator(
        "model",
        "prompt",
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

    @field_validator("negative_prompt")
    @classmethod
    def validate_negative_prompt(cls, value: str | None) -> str | None:
        """
        标准化反向提示词
        """
        if value is None:
            return None

        value = value.strip()

        return value or None

    @field_validator("resolution")
    @classmethod
    def validate_resolution(cls, value: str | None) -> str | None:
        """
        标准化视频分辨率
        """
        if value is None:
            return None

        value = value.strip().lower()

        if not value:
            raise ValueError("resolution不能为空")

        return value

    @field_validator("ratio")
    @classmethod
    def validate_ratio(cls, value: str | None) -> str | None:
        """
        校验宽高比格式
        """
        if value is None:
            return None

        value = value.strip().lower()

        if value == "adaptive":
            return value

        parts = value.split(":")

        if len(parts) != 2 or not all(item.isdigit() for item in parts):
            raise ValueError("ratio格式必须为宽:高")

        width = int(parts[0])
        height = int(parts[1])

        if width <= 0 or height <= 0:
            raise ValueError("ratio的宽和高必须大于0")

        return f"{width}:{height}"

    @field_validator(
        "videos",
        "audios",
    )
    @classmethod
    def validate_media_urls(cls, values: list[str]) -> list[str]:
        """
        校验视频和音频素材地址
        """
        normalized_values: list[str] = []

        for value in values:
            if not isinstance(value, str):
                raise ValueError("媒体地址必须是字符串")

            value = value.strip()

            if not value:
                raise ValueError("媒体地址不能为空")

            if len(value) > 8192:
                raise ValueError("媒体地址过长")

            parsed_url = urlparse(value)

            if (
                parsed_url.scheme
                not in {
                    "http",
                    "https",
                }
                or not parsed_url.netloc
            ):
                raise ValueError("媒体地址必须是有效的HTTP或HTTPS地址")

            normalized_values.append(value)

        return normalized_values

    @model_validator(mode="after")
    def validate_material_count(self) -> "VideoGenerateRequest":
        """
        限制单次请求的素材总数。

        各模型更严格的数量限制
        继续由具体Provider负责。
        """
        if self.duration == 0 or (self.duration == -1 and self.model.split("/")[-1] != "dreamkey-seedance-2-5"):
            raise ValueError("仅 DreamKey Seedance 2.5 支持智能时长 -1")
        material_count = len(self.images) + len(self.videos) + len(self.audios)

        if material_count > 50:
            raise ValueError("单次视频生成最多允许50个输入素材")

        return self


class VideoGenerateResponse(BaseModel):
    """
    统一视频生成响应。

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

    videos: list[dict[str, Any]] = Field(
        ..., min_length=1, max_length=15, description="标准化视频结果列表"
    )

    usage: (
        dict[
            str,
            Any,
        ]
        | None
    ) = Field(default=None, description="视频生成用量")

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商扩展响应信息")

    @model_validator(mode="after")
    def validate_video_outputs(self) -> "VideoGenerateResponse":
        """
        校验标准化视频输出
        """
        for video in self.videos:
            if not isinstance(video, dict):
                raise ValueError("视频结果必须是对象")

            url = video.get("url")
            inline_mp4 = (
                self.provider_name in {"apiyi", "xiaojuzi"} and video.get("mime_type") == "video/mp4"
                and isinstance(video.get("b64_json"), str) and bool(video["b64_json"])
            )
            if url is not None or not inline_mp4:
                if not isinstance(url, str) or not url.strip():
                    raise ValueError("视频结果必须包含url")
                parsed_url = urlparse(url.strip())
                if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                    raise ValueError("视频结果url必须是有效的HTTP或HTTPS地址")

            last_frame_url = video.get("last_frame_url")

            if last_frame_url is not None:
                if not isinstance(last_frame_url, str) or not last_frame_url.strip():
                    raise ValueError("last_frame_url必须是非空字符串")

                parsed_last_frame_url = urlparse(last_frame_url.strip())

                if (
                    parsed_last_frame_url.scheme
                    not in {
                        "http",
                        "https",
                    }
                    or not parsed_last_frame_url.netloc
                ):
                    raise ValueError("last_frame_url必须是有效的HTTP或HTTPS地址")

        return self
