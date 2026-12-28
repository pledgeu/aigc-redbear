from fastapi import APIRouter

from applications.hidata_backend.hidata_common_backend.src.schema.identity_schema import (
    IdentityDiscoveryResponse,
    JwksResponse,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_identity_configuration,
    get_jwks,
)

identity_router = APIRouter(
    prefix="/.well-known",
    tags=["hidata_common_backend模块"],
)


@identity_router.get(
    "/hidata-identity",
    response_model=IdentityDiscoveryResponse,
    summary="查询身份签发契约",
)
def identity_discovery() -> dict:
    return get_identity_configuration()


@identity_router.get(
    "/jwks.json",
    response_model=JwksResponse,
    summary="查询 Common JWT 公钥",
)
def jwks() -> dict:
    return get_jwks()
