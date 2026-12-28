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


IMAGE_26_CODES = frozenset({"gpt-image-2-6-text-to-image", "gpt-image-2-6-image-edit"})


class ImageGenerateRequest(BaseModel):
    """
    统一图片生成请求。

    同时支持：
    - 文生图
    - 图生图
    - 多图参考
    - 图片编辑

    该Schema是平台协议，
    不是某个供应商的官方请求结构。
    """

    model_config = ConfigDict(extra="forbid")

    model: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="模型标识，推荐使用provider/model；唯一旧模型名仍兼容",
    )

    prompt: str = Field(
        ..., min_length=1, max_length=20000, description="图片生成或编辑提示词"
    )

    negative_prompt: str | None = Field(
        default=None, max_length=5000, description="反向提示词"
    )

    images: list[str] = Field(
        default_factory=list,
        max_length=16,
        description=("参考图片URL列表；具体数量上限由Provider按模型校验"),
    )

    size: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description=(
            "目标图片尺寸或分辨率级别，"
            "例如2k、4k、1024x1024；"
            "为空时使用具体模型的默认值"
        ),
    )

    ratio: str | None = Field(
        default=None,
        min_length=3,
        max_length=20,
        description=("目标图片宽高比；为空时使用模型默认值或根据参考图片自动识别"),
    )

    output_format: Literal[
        "png",
        "jpeg",
        "gif",
        "webp",
    ] = Field(default="png", description="输出图片格式")

    quality: (
        Literal[
            "auto",
            "standard",
            "hd",
            "low",
            "medium",
            "high",
        ]
        | None
    ) = Field(default=None, description="目标图片质量级别")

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

    stream: Literal[False] = Field(
        default=False, description="当前仅支持非流式图片响应"
    )

    watermark: bool = Field(default=False, description="是否添加供应商水印")

    max_images: int = Field(default=1, ge=1, le=15, description="最大生成图片数量")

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
        校验必填文本字段
        """
        value = value.strip()

        if not value:
            raise ValueError("字段内容不能为空")

        return value

    @model_validator(mode="after")
    def validate_gif_model(self) -> "ImageGenerateRequest":
        if self.output_format == "gif":
            code = self.model.lower().removeprefix("apiyi/")
            if code not in IMAGE_26_CODES:
                raise ValueError("GIF 动图需要选择 Image2.6")
        return self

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

    @field_validator("images")
    @classmethod
    def validate_images(cls, values: list[str]) -> list[str]:
        """
        校验参考图片URL
        """
        normalized_values: list[str] = []

        for value in values:
            if not isinstance(value, str):
                raise ValueError("参考图片URL必须是字符串")

            value = value.strip()

            if not value:
                raise ValueError("参考图片URL不能为空")

            if len(value) > 8192:
                raise ValueError("参考图片URL过长")

            parsed_url = urlparse(value)

            if (
                parsed_url.scheme
                not in {
                    "http",
                    "https",
                }
                or not parsed_url.netloc
            ):
                raise ValueError("参考图片必须是有效的HTTP或HTTPS地址")

            normalized_values.append(value)

        return normalized_values

    @field_validator("size")
    @classmethod
    def validate_size(cls, value: str | None) -> str | None:
        """
        标准化图片尺寸
        """
        if value is None:
            return None

        value = value.strip().lower()

        if not value:
            raise ValueError("size不能为空")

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

        if value in {"adaptive", "auto"}:
            return value

        parts = value.split(":")

        if len(parts) != 2 or not all(
            re.fullmatch(r"\d+(?:\.\d+)?", item) for item in parts
        ):
            raise ValueError("ratio格式必须为宽:高")

        width = float(parts[0])
        height = float(parts[1])

        if width <= 0 or height <= 0:
            raise ValueError("ratio的宽和高必须大于0")

        return f"{width:g}:{height:g}"


class ImageGenerateResponse(BaseModel):
    """
    统一图片生成响应。

    Provider必须把供应商官方响应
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

    images: list[dict[str, Any]] = Field(
        ..., min_length=1, max_length=15, description="标准化图片结果列表"
    )

    usage: (
        dict[
            str,
            Any,
        ]
        | None
    ) = Field(default=None, description="图片生成用量")

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商扩展响应信息")

    @model_validator(mode="after")
    def validate_image_outputs(self) -> "ImageGenerateResponse":
        """
        每项图片结果必须包含URL或Base64内容
        """
        for image in self.images:
            if not isinstance(image, dict):
                raise ValueError("图片结果必须是对象")

            url = image.get("url")

            base64_content = image.get("b64_json") or image.get("base64")

            has_url = isinstance(url, str) and bool(url.strip())

            has_base64 = isinstance(base64_content, str) and bool(
                base64_content.strip()
            )

            if not has_url and not has_base64:
                raise ValueError("图片结果必须包含url或Base64内容")

        return self
