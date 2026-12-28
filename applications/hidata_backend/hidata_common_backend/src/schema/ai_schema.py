from typing import Any

from pydantic import BaseModel


class PublicModelSummary(BaseModel):
    code: str
    name: str
    model_type: str


class PublicModelDirectory(BaseModel):
    items: list[PublicModelSummary]


class AiProviderResponseSchema(BaseModel):
    """
    AI服务商公开信息响应。

    不返回服务商内部配置，避免泄露密钥、内部地址等敏感信息。
    """

    id: int

    code: str

    name: str

    provider_type: str | None = None

    class Config:
        from_attributes = True


class AiModelResponseSchema(BaseModel):
    """
    AI模型公开信息响应。

    pricing_config属于平台内部商业配置，
    普通用户接口不得返回。
    """

    id: int

    code: str

    name: str

    model_type: str

    input_types: list[str]

    output_types: list[str]

    default_params: dict[str, Any]

    capabilities: dict[str, Any]

    provider: AiProviderResponseSchema | None = None

    class Config:
        from_attributes = True


class AiModelPageResponseSchema(BaseModel):
    """
    AI模型分页响应。
    """

    items: list[AiModelResponseSchema]

    total: int

    offset: int

    limit: int
