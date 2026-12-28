from typing import Any

from pydantic import BaseModel, ConfigDict


class JwksResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keys: list[dict[str, Any]]


class IdentityDiscoveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issuer: str
    jwks_uri: str
    access_token_algorithms_supported: list[str]
    audiences: list[str]
    asymmetric_signing_enabled: bool
