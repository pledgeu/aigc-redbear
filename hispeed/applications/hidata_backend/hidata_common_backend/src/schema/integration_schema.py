from typing import Literal

from pydantic import BaseModel, Field


class IntegrationComponentStatus(BaseModel):
    name: str
    status: Literal["ok", "unavailable"]
    url: str | None = None
    mock_enabled: bool | None = None
    message: str | None = None


class IntegrationStatusResponse(BaseModel):
    chain: Literal["hidata_common_frontend -> hidata_common_backend -> hidata_aiend"]
    status: Literal["ok", "degraded"]
    mock_enabled: bool
    components: list[IntegrationComponentStatus]


class IntegrationMockRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class IntegrationMockResponse(BaseModel):
    trace_id: str
    status: Literal["completed"] = "completed"
    mode: Literal["mock"] = "mock"
    provider: str
    model: str
    output_text: str
