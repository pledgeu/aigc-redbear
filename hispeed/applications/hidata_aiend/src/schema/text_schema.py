from typing import (
    Any,
    Literal,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class TextGenerateRequest(BaseModel):
    """
    文本生成请求

    这是统一文本生成协议，
    不是某个供应商的官方请求结构。
    """

    model_config = ConfigDict(extra="forbid")

    model: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="模型标识，推荐使用provider/model；唯一旧模型名仍兼容",
    )

    prompt: str = Field(..., min_length=1, max_length=300000, description="生成提示词（含长剧本与规划指令）")

    images: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_images(self) -> "TextGenerateRequest":
        from urllib.parse import urlsplit

        for image in self.images:
            parsed = urlsplit(image)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or len(image) > 8192
            ):
                raise ValueError("看图输入必须是无凭据的 HTTPS 图片地址")
        return self

    prompt_key: str | None = Field(
        default="optimizer",
        min_length=1,
        max_length=100,
        description=("平台提示词模板名称；system_prompt存在时优先使用自定义内容"),
    )

    system_prompt: str | None = Field(
        default=None,
        min_length=1,
        max_length=30000,
        description=("自定义系统提示词；为空时根据prompt_key读取平台模板"),
    )

    max_tokens: int | None = Field(
        default=2000, ge=1, description=("最终回复最大Token数量，具体上限由模型决定")
    )

    max_completion_tokens: int | None = Field(
        default=None, ge=1, description=("生成总Token上限，包含思考内容和最终回答")
    )

    temperature: float | None = Field(default=0.7, ge=0, le=1, description="采样温度")

    top_p: float | None = Field(default=None, ge=0, le=1, description="核采样概率阈值")

    # 当前AIEND内部接口尚未实现SSE流式返回。
    # 不应向调用方开放尚未实现的能力。
    stream: Literal[False] = Field(default=False, description="当前仅支持非流式输出")

    thinking: bool = Field(default=True, description="是否开启深度思考")

    reasoning_effort: (
        Literal[
            "low",
            "medium",
            "high",
            "max",
        ]
        | None
    ) = Field(default=None, description="深度思考工作量")

    stop: list[str] | None = Field(
        default=None, max_length=5, description="停止词列表，最多5项"
    )

    frequency_penalty: float | None = Field(
        default=None, ge=-2, le=2, description="频率惩罚系数"
    )

    presence_penalty: float | None = Field(
        default=None, ge=-2, le=2, description="存在惩罚系数"
    )

    logprobs: bool = Field(default=False, description="是否返回Token对数概率")

    top_logprobs: int | None = Field(
        default=None, ge=0, le=20, description="返回的候选Token数量"
    )

    response_format: (
        dict[
            str,
            Any,
        ]
        | None
    ) = Field(default=None, description="结构化输出配置")

    provider_options: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商特有参数")

    @model_validator(mode="after")
    def validate_parameter_dependencies(self) -> "TextGenerateRequest":
        """
        校验参数之间的依赖关系
        """
        if self.top_logprobs is not None and not self.logprobs:
            raise ValueError("top_logprobs要求logprobs=true")

        if self.stop and any(not item.strip() for item in self.stop):
            raise ValueError("stop不能包含空字符串")

        return self


class TextGenerateResponse(BaseModel):
    """
    文本生成统一响应

    Provider必须把官方响应转换成该结构，
    Backend不能依赖供应商原始响应格式。
    """

    model_config = ConfigDict(extra="forbid")

    provider_name: str = Field(
        ..., min_length=1, max_length=100, description="供应商编码"
    )

    provider_request_id: str | None = Field(
        default=None, max_length=200, description="供应商请求ID"
    )

    model: str = Field(
        ..., min_length=1, max_length=200, description="实际调用的供应商模型ID"
    )

    created: int = Field(default=0, ge=0, description="供应商响应创建时间")

    content: str = Field(..., min_length=1, description="模型最终文本内容")

    finish_reason: str | None = Field(
        default=None, max_length=100, description="模型结束原因"
    )

    usage: (
        dict[
            str,
            Any,
        ]
        | None
    ) = Field(default=None, description="Token使用情况")

    provider_metadata: dict[
        str,
        Any,
    ] = Field(default_factory=dict, description="供应商扩展信息")
