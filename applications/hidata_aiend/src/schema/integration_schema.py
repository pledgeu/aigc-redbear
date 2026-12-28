from typing import Literal

from pydantic import BaseModel, Field


class IntegrationHealthResponse(BaseModel):
    service: Literal["hidata_aiend"] = "hidata_aiend"
    status: Literal["ok"] = "ok"
    environment: str
    mock_enabled: bool


IntegrationCapability = Literal["text", "image", "video"]


class IntegrationMockGenerateRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)
    prompt: str = Field(min_length=1, max_length=2000)
    capability: IntegrationCapability = "text"


class IntegrationMockGenerateResponse(BaseModel):
    request_id: str
    capability: IntegrationCapability = "text"
    provider: Literal["mock"] = "mock"
    model: str
    output_text: str
    output_url: str | None = None
    mode: Literal["mock"] = "mock"
