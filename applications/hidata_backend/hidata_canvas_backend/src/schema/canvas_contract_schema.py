from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import (
    CanvasEdgeSchema,
    CanvasNodeSchema,
    CanvasViewportSchema,
)


class CanvasWriteSchema(BaseModel):
    """Canonical Canvas document submitted by the Canvas frontend."""

    model_config = ConfigDict(extra="forbid")

    id: int | str | None = None
    client_id: str | None = Field(default=None, min_length=1, max_length=128)
    revision: int | None = Field(default=None, ge=1)
    title: str = Field(default="未命名画布", min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    schema_version: int = Field(default=1, ge=1)
    nodes: list[CanvasNodeSchema] = Field(default_factory=list, max_length=500)
    edges: list[CanvasEdgeSchema] = Field(default_factory=list, max_length=2000)
    viewport: CanvasViewportSchema = Field(default_factory=CanvasViewportSchema)
    metadata: dict[str, Any] = Field(default_factory=dict)
    cover_url: str | None = Field(default=None, max_length=4096)
    selected_node_id: str | None = Field(default=None, max_length=128)
    zoom: float | None = Field(default=None, ge=0.05, le=8)


class CanvasViewSchema(BaseModel):
    """Complete editor view for an existing revision. Never accepts graph data."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision: int = Field(ge=1, strict=True)
    title: str = Field(min_length=1, max_length=200)
    viewport: CanvasViewportSchema
    selected_node_id: str | None = Field(max_length=128)


class CanvasRunRequestSchema(CanvasWriteSchema):
    expected_quote: int | None = Field(default=None, ge=0)
    node_id: str = Field(min_length=1, max_length=128)
    inputs: dict[str, Any] = Field(default_factory=dict)


class CanvasPromptCheckSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(default="", max_length=200_000)
