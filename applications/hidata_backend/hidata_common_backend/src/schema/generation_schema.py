from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from ..utils.dreamkey_errors import dreamkey_problem

GenerateTaskType = Literal[
    "text_to_text",
    "text_to_image",
    "image_to_image",
    "text_to_video",
    "image_to_video",
    "video_to_video",
    "text_to_audio",
    "audio_to_text",
]

GenerateTaskStatus = Literal[
    "pending",
    "processing",
    "success",
    "failed",
    "cancelled",
]
GenerateInputFileRole = Literal[
    "reference_image",
    "first_frame",
    "last_frame",
    "input_video",
    "reference_video",
    "reference_audio",
]


class GenerateTaskInputFileSchema(BaseModel):
    """
    生成任务输入文件。

    file_id关联用户文件；ark_portrait_asset_id关联已授权的方舟人像素材；
    role表示该文件在生成任务中的用途。
    """

    model_config = ConfigDict(extra="forbid")

    file_id: int | None = Field(default=None, gt=0, description="用户文件ID")

    ark_portrait_asset_id: int | None = Field(
        default=None,
        gt=0,
        description="对应生成平台的已授权人像素材本地记录ID",
    )

    role: GenerateInputFileRole | Annotated[str, Field(pattern=r"^supplier_[A-Za-z][A-Za-z0-9_]{0,63}$")] = Field(
        ...,
        description=("文件用途：参考图片、首帧、尾帧、待编辑视频、参考视频或参考音频"),
    )

    @model_validator(mode="after")
    def validate_source_identifier(self):
        """每个输入项只能引用一种素材来源。"""
        identifiers = (self.file_id, self.ark_portrait_asset_id)

        if sum(identifier is not None for identifier in identifiers) != 1:
            raise ValueError("file_id与ark_portrait_asset_id必须且只能填写一个")

        if self.ark_portrait_asset_id is not None and self.role not in {"reference_image", "first_frame", "last_frame"}:
            raise ValueError("人像素材只能作为参考图、首帧或尾帧使用")

        return self


class GenerateTaskCreateSchema(BaseModel):
    """
    创建生成任务请求
    """

    model_code: str = Field(..., min_length=1, max_length=100, description="AI模型编码")

    task_type: GenerateTaskType = Field(..., description="生成任务类型")

    title: str | None = Field(default=None, max_length=200, description="任务标题")

    prompt: str = Field(
        ..., min_length=1, max_length=100000, description="生成提示词或需要合成的文本"
    )

    negative_prompt: str | None = Field(
        default=None, max_length=5000, description="反向提示词"
    )

    params: dict[str, Any] = Field(default_factory=dict, description="模型生成参数")

    input_files: list[GenerateTaskInputFileSchema] = Field(
        default_factory=list,
        max_length=50,
        description=("生成任务输入文件列表；数组顺序同时决定参考素材顺序"),
    )

    @field_validator("model_code")
    @classmethod
    def validate_model_code(cls, value: str) -> str:
        """
        清理并校验模型编码
        """
        value = value.strip()

        if not value:
            raise ValueError("模型编码不能为空")

        return value

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        """
        清理任务标题
        """
        if value is None:
            return None

        value = value.strip()

        return value or None

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        """
        清理并校验提示词
        """
        value = value.strip()

        if not value:
            raise ValueError("提示词不能为空")

        return value

    @field_validator("negative_prompt")
    @classmethod
    def validate_negative_prompt(cls, value: str | None) -> str | None:
        """
        清理反向提示词
        """
        if value is None:
            return None

        value = value.strip()

        return value or None

    @field_validator("input_files")
    @classmethod
    def validate_input_files(
        cls, value: list[GenerateTaskInputFileSchema]
    ) -> list[GenerateTaskInputFileSchema]:
        """
        校验输入文件不能重复
        """
        source_identifiers = [
            (
                "ark_portrait_asset"
                if item.ark_portrait_asset_id is not None
                else "file",
                item.ark_portrait_asset_id or item.file_id,
            )
            for item in value
        ]

        if len(source_identifiers) != len(set(source_identifiers)):
            raise ValueError("输入素材不能重复")

        return value


class GenerateTaskQuoteResponseSchema(BaseModel):
    """
    生成任务预估报价响应。

    只返回当前请求预计消耗的积分，
    不向客户端暴露供应商成本、利润率或完整定价规则。

    quote_token必须在创建任务时通过请求头原样回传，
    服务端以该凭证锁定用户已经确认的报价。
    """

    model_code: str = Field(..., description="AI模型编码")

    task_type: GenerateTaskType = Field(..., description="生成任务类型")

    quoted_point: int = Field(..., ge=0, description="当前请求预计消耗积分")

    quote_token: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="服务端签名的生成报价凭证",
    )

    expires_at: datetime = Field(..., description="报价凭证过期时间")


class GenerateTaskOutputResponseSchema(BaseModel):
    """
    生成任务输出结果
    """

    id: int

    output_type: str

    file_id: int | None = None

    public_url: str | None = None

    content: str | None = None

    metadata: dict[str, Any] = Field(default_factory=dict)

    sort_order: int

    created_at: datetime


class PublicGenerationTaskResponse(BaseModel):
    """Keep historical diagnostics internal, including persisted route state."""

    def _input_problem(self):
        return dreamkey_problem(
            getattr(self, "model_code", None), getattr(self, "error_message", None),
            getattr(self, "error_code", None),
        )

    @field_serializer('error_message', check_fields=False)
    def public_error_message(self, value):
        if getattr(self, "reconciliation_manual_required", False):
            return "任务需要人工核对，冻结积分已保留。请联系支持并提供任务编号，核对前请勿重复提交。"
        problem = self._input_problem()
        if problem:
            return problem[1]
        return '当前算力紧张，请稍后重试。' if value else value

    @field_serializer('error_code', check_fields=False)
    def public_error_code(self, value):
        if getattr(self, "reconciliation_manual_required", False):
            return "RECONCILIATION_MANUAL_REQUIRED"
        problem = self._input_problem()
        if problem:
            return problem[0]
        return 'GENERATION_CAPACITY_BUSY' if value else value

    @field_serializer('result_summary', check_fields=False)
    def public_result_summary(self, value):
        return {key: item for key, item in (value or {}).items()
                if not key.startswith('_') and key not in {
                    'provider_error', 'provider_code', 'provider_task_id', 'failure_history',
                }}


class GenerateTaskListItemSchema(PublicGenerationTaskResponse):
    """
    生成任务列表项
    """

    id: int

    task_id: str

    model_id: int | None = None

    model_code: str | None = None

    model_name: str | None = None

    task_type: str

    status: str

    progress: int

    title: str | None = None

    prompt: str | None = None

    quoted_point: int

    cost_point: int

    error_message: str | None = None

    submitted_at: datetime

    finished_at: datetime | None = None

    created_at: datetime


class GenerateTaskPageResponseSchema(BaseModel):
    """
    生成任务分页响应
    """

    items: list[GenerateTaskListItemSchema]

    total: int

    offset: int

    limit: int


class GenerateTaskDetailResponseSchema(PublicGenerationTaskResponse):
    """
    生成任务详情响应
    """

    id: int

    task_id: str

    model_id: int | None = None

    model_code: str | None = None

    model_name: str | None = None

    task_type: str

    status: str

    progress: int

    title: str | None = None

    prompt: str | None = None

    negative_prompt: str | None = None

    params: dict[str, Any] = Field(default_factory=dict)

    input_files: list[dict[str, Any]] = Field(default_factory=list)

    result_summary: dict[str, Any] = Field(default_factory=dict)

    reconciliation_manual_required: bool = False

    quoted_point: int

    cost_point: int

    error_code: str | None = None

    error_message: str | None = None

    submitted_at: datetime

    started_at: datetime | None = None

    finished_at: datetime | None = None

    created_at: datetime

    updated_at: datetime

    outputs: list[GenerateTaskOutputResponseSchema] = Field(default_factory=list)


GenerationQuotaBlockedReason = Literal[
    "generation_disabled",
    "concurrency_limit_reached",
    "daily_limit_reached",
]


class GenerationQuotaResponseSchema(BaseModel):
    """
    当前用户生成额度响应
    """

    subscription_id: int

    plan_id: int

    plan_code: str

    generation_enabled: bool

    can_submit: bool

    blocked_reason: GenerationQuotaBlockedReason | None = None

    max_concurrent_tasks: int

    active_tasks: int

    remaining_concurrent_tasks: int

    max_tasks_per_day: int | None = None

    submitted_tasks_today: int

    remaining_tasks_today: int | None = None

    daily_period_start: datetime

    daily_period_end: datetime
