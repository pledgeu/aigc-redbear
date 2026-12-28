from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from applications.hidata_backend.hidata_canvas_backend.src.schema.domain_common_schema import (
    StrictRequestModel,
    validate_media_url,
)

CanvasStatus = Literal[
    "draft",
    "published",
    "archived",
]
CanvasNodeType = Literal[
    "text",
    "scene3d",
    "image",
    "video",
    "music",
    "audio",
    "asset",
    "timeline",
]
CanvasNodeStatus = Literal[
    "idle",
    "uploading",
    "running",
    "pending",
    "processing",
    "succeeded",
    "success",
    "failed",
    "cancelled",
]
CanvasTaskStatus = Literal[
    "running",
    "succeeded",
    "failed",
]
JsonObject = dict[str, Any]


class CanvasReferenceRoleSchema(StrictRequestModel):
    url: str = Field(min_length=1, max_length=4096)
    role: Literal[
        "first_frame",
        "last_frame",
        "reference_image",
        "reference_video",
    ]

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        checked = validate_media_url(value)
        if checked is None:
            raise ValueError("参考媒体地址不能为空")
        return checked


class CanvasViewportSchema(StrictRequestModel):
    x: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    y: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    panX: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    panY: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    zoom: float | None = Field(default=None, ge=0.05, le=8)


class CanvasNodeSchema(StrictRequestModel):
    id: str = Field(min_length=1, max_length=128)
    type: CanvasNodeType
    name: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=128)
    role: Literal["source", "result"] | None = None
    x: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    y: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    inputPorts: list[str] = Field(default_factory=list, max_length=32)
    outputPorts: list[str] = Field(default_factory=list, max_length=32)
    input_ports: list[str] = Field(default_factory=list, max_length=32)
    output_ports: list[str] = Field(default_factory=list, max_length=32)
    inputs: JsonObject = Field(default_factory=dict)
    outputs: JsonObject = Field(default_factory=dict)
    config: JsonObject = Field(default_factory=dict)
    data: JsonObject = Field(default_factory=dict)
    status: CanvasNodeStatus | None = None
    error: str | None = Field(default=None, max_length=2000)
    outputUrl: str | None = Field(default=None, max_length=4096)
    outputText: str | None = Field(default=None, max_length=200_000)
    taskId: str | int | None = None
    model: str | None = Field(default=None, max_length=100)
    ratio: str | None = Field(default=None, max_length=20)
    resolution: str | None = Field(default=None, max_length=32)
    quality: str | None = Field(default=None, max_length=32)
    duration: float | None = Field(default=None, ge=0, le=3600)
    frame_rate: float | None = Field(default=None, ge=1, le=240)
    generate_audio: bool | None = None
    imageSize: str | None = Field(default=None, max_length=32)
    videoModel: str | None = Field(default=None, max_length=100)
    generation_mode: str | None = Field(default=None, max_length=64)
    image_mode: str | None = Field(default=None, max_length=64)
    imageEditMode: str | None = Field(default=None, max_length=64)
    reference_images: list[str] = Field(default_factory=list, max_length=16)
    reference_image_roles: list[CanvasReferenceRoleSchema] = Field(
        default_factory=list,
        max_length=16,
    )
    size: JsonObject | None = None
    runtime: JsonObject | None = None
    z_index: int | float | str | None = None
    metadata: JsonObject = Field(default_factory=dict)
    position: JsonObject | None = None

    @field_validator(
        "inputPorts",
        "outputPorts",
        "input_ports",
        "output_ports",
        mode="before",
    )
    @classmethod
    def normalize_legacy_ports(cls, values: Any) -> Any:
        """将旧版结构化端口描述转换成稳定的端口 ID。"""
        if values is None:
            return []
        if not isinstance(values, list):
            return values

        normalized: list[str] = []
        for value in values:
            if isinstance(value, str):
                port_id = value.strip()
            elif isinstance(value, dict):
                port_id = str(
                    value.get("id") or value.get("port_id") or value.get("name") or ""
                ).strip()
            else:
                port_id = ""
            if not port_id:
                raise ValueError("Canvas端口缺少有效标识")
            if port_id not in normalized:
                normalized.append(port_id)
        return normalized

    @model_validator(mode="before")
    @classmethod
    def discard_non_durable_output_url(cls, value: Any) -> Any:
        """清除浏览器临时地址，避免将 blob URL 持久化。"""
        if not isinstance(value, dict):
            return value
        output_url = value.get("outputUrl")
        if output_url is None:
            return value
        try:
            validate_media_url(output_url)
        except (TypeError, ValueError, AttributeError):
            cleaned = dict(value)
            cleaned["outputUrl"] = None
            return cleaned
        return value

    @field_validator("outputUrl")
    @classmethod
    def validate_output_url(cls, value: str | None) -> str | None:
        return validate_media_url(value)

    @field_validator("reference_images")
    @classmethod
    def validate_reference_images(cls, values: list[str]) -> list[str]:
        return [
            checked
            for value in values
            if (checked := validate_media_url(value)) is not None
        ]


class CanvasEdgeSchema(StrictRequestModel):
    id: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1, max_length=128)
    target: str = Field(min_length=1, max_length=128)
    sourceOutput: str | None = Field(default=None, max_length=64)
    targetInput: str | None = Field(default=None, max_length=64)
    source_output: str | None = Field(default=None, max_length=64)
    target_input: str | None = Field(default=None, max_length=64)
    from_: str | None = Field(default=None, alias="from", max_length=128)
    to: str | None = Field(default=None, max_length=128)
    metadata: JsonObject = Field(default_factory=dict)
    data_type: str | None = Field(default=None, max_length=32)

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_endpoints(cls, value: Any) -> Any:
        """兼容端点使用结构化节点描述的旧版连线。"""
        if not isinstance(value, dict):
            return value

        normalized = dict(value)
        endpoint_fields = (
            ("source", "source_output"),
            ("target", "target_input"),
            ("from", "source_output"),
            ("to", "target_input"),
        )
        for endpoint_key, port_key in endpoint_fields:
            endpoint = normalized.get(endpoint_key)
            if not isinstance(endpoint, dict):
                continue
            node_id = str(
                endpoint.get("node_id")
                or endpoint.get("id")
                or endpoint.get("nodeId")
                or ""
            ).strip()
            if not node_id:
                raise ValueError("Canvas连线端点缺少节点标识")
            normalized[endpoint_key] = node_id
            if not normalized.get(port_key):
                port_id = str(
                    endpoint.get("port_id")
                    or endpoint.get("portId")
                    or endpoint.get("port")
                    or ""
                ).strip()
                if port_id:
                    normalized[port_key] = port_id
        return normalized


class CanvasDocumentSchema(StrictRequestModel):
    """可持久化画布文档的公共字段。"""

    @classmethod
    def value_budget(cls, value: Any) -> int:
        # Match the editor's graph budget. Keep the small-document limit and
        # individual field, depth, node and edge guards on every write.
        if not isinstance(value, dict):
            return cls.json_max_total_values
        nodes, edges = value.get("nodes"), value.get("edges")
        n = len(nodes) if isinstance(nodes, list) else 0
        e = len(edges) if isinstance(edges, list) else 0
        return max(cls.json_max_total_values, min(65_536, 128 * n + 8 * e))

    title: str = Field(
        default="未命名画布",
        min_length=1,
        max_length=200,
        description="画布标题",
    )
    description: str | None = Field(
        default=None,
        max_length=5000,
        description="画布描述",
    )
    schema_version: int = Field(
        default=1,
        ge=1,
        description="画布文档结构版本",
    )
    nodes: list[CanvasNodeSchema] = Field(
        default_factory=list,
        max_length=500,
        description="画布节点",
    )
    edges: list[CanvasEdgeSchema] = Field(
        default_factory=list,
        max_length=2000,
        description="画布连接线",
    )
    viewport: CanvasViewportSchema = Field(default_factory=CanvasViewportSchema)
    metadata: JsonObject = Field(
        default_factory=dict,
        description="画布扩展信息",
    )
    cover_url: str | None = Field(
        default=None,
        max_length=4096,
        description="画布卡片封面地址",
    )

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("画布标题不能为空")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("cover_url")
    @classmethod
    def validate_cover_url(cls, value: str | None) -> str | None:
        return validate_media_url(value)

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("Canvas节点ID不能重复")

        known_node_ids = set(node_ids)
        edge_ids: set[str] = set()
        for edge in self.edges:
            if edge.id in edge_ids:
                raise ValueError(f"Canvas连线ID重复：{edge.id}")
            edge_ids.add(edge.id)
            if edge.source not in known_node_ids:
                raise ValueError(f"Canvas连线引用了不存在的起点节点：{edge.source}")
            if edge.target not in known_node_ids:
                raise ValueError(f"Canvas连线引用了不存在的终点节点：{edge.target}")
        return self


class CanvasCreateSchema(CanvasDocumentSchema):
    """创建画布请求。"""


class CanvasSaveSchema(CanvasDocumentSchema):
    """保存已有画布请求。"""

    revision: int = Field(
        ge=1,
        description="客户端当前持有的画布版本号",
    )


class CanvasStatusUpdateSchema(StrictRequestModel):
    """修改画布状态请求。"""

    status: CanvasStatus
    revision: int = Field(
        ge=1,
        description="客户端当前持有的画布版本号",
    )


class CanvasNodeRunSchema(StrictRequestModel):
    """提交已保存画布中的单个生成节点。"""

    canvas_id: int = Field(ge=1, description="画布ID")
    node_id: str = Field(min_length=1, max_length=128, description="节点ID")
    revision: int = Field(ge=1, description="客户端当前画布版本号")


class CanvasNodeTaskResponseSchema(StrictRequestModel):
    """画布节点生成任务的统一响应。"""

    task_id: str
    canvas_id: int
    canvas_no: str
    node_id: str
    revision: int
    status: CanvasTaskStatus
    progress: int = Field(default=0, ge=0, le=100)
    generation_stage: str
    reconciliation_manual_required: bool = False
    retry_after_ms: int | None = Field(default=None, ge=0)
    queue_wait_seconds: float = Field(default=0, ge=0)
    output_url: str | None = None
    output_text: str | None = None
    outputs: list[JsonObject] = Field(default_factory=list)
    quoted_point: int = Field(default=0, ge=0)
    cost_point: int = Field(default=0, ge=0)
    error: str | None = None


class CanvasListItemSchema(StrictRequestModel):
    """画布列表项。"""

    id: int
    canvas_no: str
    title: str
    description: str | None = None
    schema_version: int
    cover_url: str | None = None
    node_count: int
    edge_count: int
    status: CanvasStatus
    revision: int
    last_opened_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CanvasPageResponseSchema(StrictRequestModel):
    """画布分页响应。"""

    items: list[CanvasListItemSchema]
    total: int
    offset: int
    limit: int


class CanvasDetailResponseSchema(CanvasListItemSchema):
    """画布详情响应。"""

    # A stored graph also includes generated defaults for up to 500 nodes
    # and 2,000 edges plus server-owned runtime data.
    json_max_total_values = 131_072

    nodes: list[JsonObject] = Field(default_factory=list)
    edges: list[JsonObject] = Field(default_factory=list)
    viewport: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)
