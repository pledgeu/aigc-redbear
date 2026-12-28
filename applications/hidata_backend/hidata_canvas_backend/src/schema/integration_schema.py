from typing import Any, Literal

from pydantic import BaseModel, Field


class IntegrationStatusResponse(BaseModel):
    chain: str
    status: Literal["ok", "degraded"]
    components: list[dict[str, Any]]
    storage_flows: list[str]


class IntegrationRoundtripRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    filename: str = Field(default="canvas-reference.png", min_length=1, max_length=255)
    content_type: str = Field(default="image/png", min_length=1, max_length=100)
    content_length: int = Field(default=1024, ge=1, le=200 * 1024 * 1024)


class IntegrationRoundtripResponse(BaseModel):
    trace_id: str
    status: Literal["completed"] = "completed"
    aiend: dict[str, Any]
    upload_session: dict[str, Any]
    upload_confirmation: dict[str, Any]
    provider_transfer: dict[str, Any]
    application_server_file_bytes: Literal[0] = 0
