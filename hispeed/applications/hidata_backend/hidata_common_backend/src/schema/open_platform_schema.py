import math
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, field_validator, model_serializer, model_validator


PublicId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,99}$")]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PublicStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
MediaType = Literal["image", "audio", "video", "text"]
TaskType = Literal["text_to_image", "image_to_image", "text_to_audio", "text_to_video", "image_to_video", "text_to_text", "video_to_video"]
FileRole = Literal["reference_image", "first_frame", "last_frame", "reference_audio", "reference_video", "input_video"] | Annotated[str, Field(pattern=r"^supplier_[A-Za-z][A-Za-z0-9_]{0,63}$")]
IMAGE_PARAMETERS = {
    "size": "string", "ratio": "string", "quality": "string", "output_format": "string",
    "seed": "integer", "max_images": "integer", "watermark": "boolean", "guidance_scale": "number",
}
VIDEO_PARAMETERS = {
    "resolution": "string", "ratio": "string", "duration": "integer", "fps": "integer",
    "seed": "integer", "guidance_scale": "number", "generate_audio": "boolean",
    "watermark": "boolean", "return_last_frame": "boolean",
}
AUDIO_PARAMETERS = {
    "speaker": "string", "language": "string", "emotion": "string", "output_format": "string",
    "sample_rate": "integer", "bit_rate": "integer", "speed": "number", "volume": "number",
    "pitch": "number", "enable_subtitle": "boolean", "voice_prompt": "string", "music_mode": "string",
    "lyrics": "string", "music_style": "string", "music_title": "string", "vocal_gender": "string",
    "duration": "integer",
}
PARAMETERS_BY_TASK = {"text_to_image": IMAGE_PARAMETERS, "image_to_image": IMAGE_PARAMETERS,
                      "text_to_audio": AUDIO_PARAMETERS, "text_to_video": VIDEO_PARAMETERS,
                      "image_to_video": VIDEO_PARAMETERS, "video_to_video": VIDEO_PARAMETERS,
                      "text_to_text": {"max_tokens": "integer", "temperature": "number"}}


def _typed(value: Any, kind: str, name: str = "") -> bool:
    if kind == "string":
        maximum = {"lyrics": 5000, "voice_prompt": 2000, "music_style": 1000, "music_title": 100}.get(name, 160)
        return isinstance(value, str) and 0 < len(value) <= maximum
    if kind == "boolean":
        return type(value) is bool
    if kind == "integer":
        return type(value) is int and -(2**63) <= value < 2**63
    return type(value) in {int, float} and -1e100 <= value <= 1e100 and math.isfinite(value)


def _check_value(name: str, value: Any, rule: dict) -> None:
    if not _typed(value, rule["type"], name):
        raise ValueError(f"参数 {name} 类型或长度无效")
    if "enum" in rule and value not in rule["enum"]:
        raise ValueError(f"参数 {name} 不在允许值中")
    if "minimum" in rule and value < rule["minimum"] or "maximum" in rule and value > rule["maximum"]:
        raise ValueError(f"参数 {name} 超出允许范围")


def validate_publication_parameters(parameters: dict, defaults: dict, task_type: str = "text_to_image") -> None:
    if task_type not in PARAMETERS_BY_TASK:
        raise ValueError("不支持的任务类型")
    if not isinstance(parameters, dict) or not isinstance(defaults, dict):
        raise ValueError("参数定义和默认值必须是对象")
    for name, rule in parameters.items():
        if name not in PARAMETERS_BY_TASK[task_type] or not isinstance(rule, dict):
            raise ValueError(f"不支持的公开参数 {name}")
        if set(rule) - {"type", "enum", "minimum", "maximum", "default"} or rule.get("type") != PARAMETERS_BY_TASK[task_type][name]:
            raise ValueError(f"参数 {name} 定义无效")
        if "enum" in rule:
            choices = rule["enum"]
            if not isinstance(choices, list) or not 1 <= len(choices) <= 100:
                raise ValueError(f"参数 {name} 枚举无效")
            if not all(_typed(v, rule["type"], name) for v in choices):
                raise ValueError(f"参数 {name} 枚举类型无效")
        for bound in ("minimum", "maximum"):
            if bound in rule and (rule["type"] not in {"integer", "number"} or not _typed(rule[bound], rule["type"])):
                raise ValueError(f"参数 {name} 数值边界无效")
        if "minimum" in rule and "maximum" in rule and rule["minimum"] > rule["maximum"]:
            raise ValueError(f"参数 {name} 数值范围无效")
        if "default" in rule:
            _check_value(name, rule["default"], rule)
            if name in defaults and defaults[name] != rule["default"]:
                raise ValueError(f"参数 {name} 的两个默认值不一致")
    resolve_parameters(parameters, {}, defaults)


def resolve_parameters(rules: dict, defaults: dict, supplied: dict) -> dict:
    values = {name: rule["default"] for name, rule in rules.items() if "default" in rule}
    values.update(defaults)
    values.update(supplied)
    for name, value in values.items():
        if name not in rules:
            raise ValueError("请求包含未发布的参数")
        if name == "duration" and type(value) is float and value.is_integer():
            values[name] = value = int(value)
        _check_value(name, value, rules[name])
    return values


class InputFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: int = Field(strict=True, gt=0, le=2**63 - 1)
    role: FileRole


class FileInputRole(BaseModel):
    role: FileRole
    type: MediaType
    required: bool
    max_count: int
    label: str | None = None
    max_bytes: int | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        return {key: value for key, value in data.items() if key not in {"label", "max_bytes"} or value is not None}


class FileInputs(BaseModel):
    min_files: int
    max_files: int
    roles: list[FileInputRole]
    required_groups: list[list[FileRole]] = Field(default_factory=list)


class UploadedFile(BaseModel):
    file_id: int
    type: MediaType
    mime_type: str
    size_bytes: int
    name: str
    created_at: datetime


class ApplicationFile(UploadedFile):
    source: Literal["upload", "generation"]


class ApplicationFileList(BaseModel):
    items: list[ApplicationFile]
    total: int


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: PublicId
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
    parameters: dict[str, Any] = Field(default_factory=dict, max_length=100)
    input_files: list[InputFile] = Field(default_factory=list, max_length=50)
    max_points: int | None = Field(default=None, strict=True, ge=0, le=2**63 - 1)

    @field_validator("input_files")
    @classmethod
    def unique_files(cls, value):
        if len({item.file_id for item in value}) != len(value):
            raise ValueError("输入文件重复")
        return value

    @field_validator("parameters")
    @classmethod
    def normalize_duration(cls, params):
        value = params.get("duration")
        if type(value) is float and value.is_integer():
            return {**params, "duration": int(value)}
        return params


class NamedResource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: DisplayName


KeySpendLimit = Annotated[Decimal, Field(ge=Decimal('0.01'), le=Decimal('999999999.99'),
    max_digits=11, decimal_places=2, allow_inf_nan=False)]


class KeyCreate(NamedResource):
    spend_limit_cny: KeySpendLimit | None = None


class KeyEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: DisplayName | None = None
    spend_limit_cny: KeySpendLimit | None = None

    @field_validator('name')
    @classmethod
    def non_null_name(cls, value):
        if value is None:raise ValueError('名称不能为空')
        return value


class WebhookSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)
    enabled: bool = Field(strict=True)


class PublicMediaCategory(BaseModel):
    category: str


class PublicBilling(BaseModel):
    settled: bool = False
    capped_at_quote: bool = False


class PublicModel(BaseModel):
    id: str
    name: str
    description: str
    modality: MediaType
    task_type: TaskType
    file_inputs: FileInputs
    pricing_unit: Literal["points"] = "points"
    defaults: dict
    parameters: dict
    input_schema: dict = Field(default_factory=dict)
    model_version: int = 1
    supplier: PublicMediaCategory | None = None
    published_at: datetime | None = None
    protocols: dict[str, dict] = Field(default_factory=dict)


class PublicModelList(BaseModel):
    items: list[PublicModel]


class OpenAIModelSummary(BaseModel):
    id: str
    object: Literal['model'] = 'model'
    created: int = 0
    owned_by: Literal['hispeed'] = 'hispeed'


class PublicOpenAIModel(PublicModel, OpenAIModelSummary):
    pass


class OpenAIModelList(PublicModelList):
    object: Literal['list'] = 'list'
    data: list[OpenAIModelSummary]


class OpenAIImageRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    model: PublicId
    prompt: Annotated[str, StringConstraints(min_length=1, max_length=20000)]
    n: Annotated[StrictInt, Field(ge=1, le=10)] = 1
    size: Annotated[str, StringConstraints(min_length=1, max_length=32)] = '1024x1024'
    quality: Annotated[str, StringConstraints(min_length=1, max_length=32)] = 'auto'
    response_format: Literal['b64_json', 'url'] = 'b64_json'
    output_format: Literal['png', 'jpeg', 'webp'] | None = None
    background: Literal['auto', 'transparent', 'opaque'] = 'auto'
    style: Literal['natural', 'vivid'] | None = None
    output_compression: Annotated[StrictInt, Field(ge=0, le=100)] | None = None
    moderation: Literal['auto', 'low'] = 'auto'
    user: Annotated[str, StringConstraints(max_length=256)] | None = None
    stream: bool = False
    partial_images: Annotated[StrictInt, Field(ge=0, le=0)] = 0
    max_points: Annotated[StrictInt, Field(ge=0, le=2**63-1)] | None = None

    @model_validator(mode='before')
    @classmethod
    def optional_nulls_use_defaults(cls, value):
        if not isinstance(value, dict):return value
        defaults={'n','size','quality','response_format','background','moderation','stream'}
        return {key:item for key,item in value.items() if item is not None or key not in defaults}


class Quote(BaseModel):
    quoted_points: int
    expires_at: datetime


class Output(BaseModel):
    file_id: int
    type: MediaType
    url: str = Field(description="媒体内容端点；携带与任务查询相同的认证，以字节流读取结果。")


class TaskError(BaseModel):
    code: str
    message: str
    retryable: bool


class PublicGeneration(BaseModel):
    task_id: str
    model: str
    prompt: str
    task_type: TaskType
    input_files: list[InputFile]
    parameters: dict
    status: PublicStatus
    source: Literal["api", "playground"]
    quoted_points: int
    charged_points: int
    created_at: datetime
    finished_at: datetime | None
    status_url: str
    outputs: list[Output]
    text_outputs: list[dict] = Field(default_factory=list)
    billing: PublicBilling | None = None
    reconciliation_required: bool = False
    reconciliation_manual_required: bool = False
    error: TaskError | None
    archived: bool = False


class GenerationList(BaseModel):
    items: list[PublicGeneration]
    total: int
    capabilities: dict[str, bool] = Field(default_factory=lambda: {
        "source_filter": True, "task_search": True, "archive": True,
    })


class ModelUsage(BaseModel):
    model: str
    request_count: int
    charged_points: int = 0


class UsageSeries(ModelUsage):
    pass


class UsageDay(BaseModel):
    date: str
    request_count: int
    charged_points: int
    models: list[UsageSeries] = Field(default_factory=list)


class Usage(BaseModel):
    request_count: int
    charged_points: int
    period_days: int
    top_models: list[ModelUsage]
    model_count: int = 0
    succeeded_count: int = 0
    failed_count: int = 0
    active_count: int = 0
    timezone: str = "Asia/Shanghai"
    start_at: datetime | None = None
    end_at: datetime | None = None
    daily: list[UsageDay] = Field(default_factory=list)
    models: list[ModelUsage] = Field(default_factory=list)
    chart_models: list[str] = Field(default_factory=list)


class GenerationArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: bool = Field(strict=True)
