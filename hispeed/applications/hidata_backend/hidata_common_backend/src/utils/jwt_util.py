from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import Cookie, HTTPException, Request, status

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from .auth_cookie import ACCESS_COOKIE

JWT_ALGORITHM = settings.JWT_ALGORITHM or "HS256"
JWT_SECRET = settings.JWT_SECRET
SYMMETRIC_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}
ASYMMETRIC_JWT_ALGORITHMS = {"RS256", "RS384", "RS512"}
ALLOWED_JWT_ALGORITHMS = SYMMETRIC_JWT_ALGORITHMS | ASYMMETRIC_JWT_ALGORITHMS
if JWT_ALGORITHM not in ALLOWED_JWT_ALGORITHMS:
    raise RuntimeError("JWT_ALGORITHM 配置不受支持")


def _normalize_pem(value: str | None) -> str:
    return str(value or "").strip().replace("\\n", "\n")


JWT_KEY_ID = str(settings.JWT_KEY_ID or "hidata-common-1").strip()
if JWT_ALGORITHM in ASYMMETRIC_JWT_ALGORITHMS:
    JWT_SIGNING_KEY = _normalize_pem(settings.JWT_PRIVATE_KEY)
    JWT_VERIFICATION_KEY = _normalize_pem(settings.JWT_PUBLIC_KEY)
    if not JWT_SIGNING_KEY or not JWT_VERIFICATION_KEY or not JWT_KEY_ID:
        raise RuntimeError(
            "RS JWT 必须配置 JWT_PRIVATE_KEY、JWT_PUBLIC_KEY 和 JWT_KEY_ID"
        )
else:
    if not JWT_SECRET:
        raise RuntimeError("环境变量 JWT_SECRET 未配置")
    if len(JWT_SECRET.encode("utf-8")) < 32:
        raise RuntimeError("JWT_SECRET 长度不能小于 32 字节")
    JWT_SIGNING_KEY = JWT_SECRET
    JWT_VERIFICATION_KEY = JWT_SECRET

JWT_ISSUER = str(settings.JWT_ISSUER or "hidata-common").strip()
JWT_AUDIENCE = str(settings.JWT_AUDIENCE or "hidata_common_backend").strip()
JWT_AUDIENCES = tuple(
    item.strip()
    for item in str(settings.JWT_AUDIENCES or "").split(",")
    if item.strip()
)
JWT_LEGACY_CLAIMS_ALLOWED = bool(settings.JWT_LEGACY_CLAIMS_ALLOWED)
if not JWT_ISSUER or not JWT_AUDIENCE or JWT_AUDIENCE not in JWT_AUDIENCES:
    raise RuntimeError("JWT issuer/audience 配置无效")

try:
    JWT_EXPIRE_MINUTES = int(settings.JWT_EXPIRE_MINUTES or "15")
except (TypeError, ValueError) as exc:
    raise RuntimeError("JWT_EXPIRE_MINUTES 必须是整数") from exc
if JWT_EXPIRE_MINUTES < 1:
    raise RuntimeError("JWT_EXPIRE_MINUTES 必须大于 0")

REQUIRED_ACCESS_CLAIMS = ("sub", "iat", "exp", "iss", "aud", "jti", "token_use")


def create_access_token(
    user_id: int,
    account: str,
    session_id: str | None = None,
    session_version: int | None = None,
) -> str:
    """Create the platform access token owned by Common Backend."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "account": account,
        "iat": now,
        "exp": now + timedelta(minutes=JWT_EXPIRE_MINUTES),
        "iss": JWT_ISSUER,
        "aud": list(JWT_AUDIENCES),
        "jti": uuid4().hex,
        "token_use": "access",
    }
    if session_id is not None:
        payload.update(sid=session_id, sv=session_version)
    headers = (
        {"kid": JWT_KEY_ID} if JWT_ALGORITHM in ASYMMETRIC_JWT_ALGORITHMS else None
    )
    return jwt.encode(
        payload,
        JWT_SIGNING_KEY,
        algorithm=JWT_ALGORITHM,
        headers=headers,
    )


def _decode_strict(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        JWT_VERIFICATION_KEY,
        algorithms=[JWT_ALGORITHM],
        audience=JWT_AUDIENCE,
        issuer=JWT_ISSUER,
        options={"require": list(REQUIRED_ACCESS_CLAIMS)},
    )


def _decode_legacy(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        JWT_VERIFICATION_KEY,
        algorithms=[JWT_ALGORITHM],
        options={"verify_aud": False, "verify_iss": False},
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate a Common-issued access token for Common Backend."""
    try:
        if JWT_ALGORITHM in ASYMMETRIC_JWT_ALGORITHMS:
            header = jwt.get_unverified_header(token)
            if header.get("kid") != JWT_KEY_ID:
                raise jwt.InvalidTokenError("JWT kid 不受信任")
        try:
            payload = _decode_strict(token)
        except jwt.MissingRequiredClaimError:
            if not JWT_LEGACY_CLAIMS_ALLOWED:
                raise
            payload = _decode_legacy(token)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期，请重新登录",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的登录凭证",
        ) from exc

    if not isinstance(payload, dict) or payload.get("token_use") not in {
        None,
        "access",
    }:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的登录凭证",
        )
    if settings.AUTH_SESSIONS_ENABLED:
        from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
            AuthSessionService,
        )

        AuthSessionService.validate_access_payload(payload)
    return payload


def get_user_id_from_token(token: str) -> int:
    payload = decode_access_token(token)
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的登录凭证",
        ) from exc
    if user_id < 1:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的登录凭证",
        )
    return user_id


def get_current_user_id(request: Request, access_token: str | None = Cookie(default=None, alias=ACCESS_COOKIE)) -> int:
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录",
        )
    user_id = get_user_id_from_token(access_token)
    expected_user = request.headers.get("X-Hidata-User-Id")
    if expected_user is not None and expected_user != str(user_id):
        raise HTTPException(status_code=409, detail="登录账号已切换，请刷新页面后重新选择当前账号的素材",
                            headers={"X-Hidata-Account-Changed": "1"})
    return user_id


def get_jwks() -> dict[str, list[dict[str, Any]]]:
    """Publish verification keys without exposing a symmetric JWT secret."""
    if JWT_ALGORITHM not in ASYMMETRIC_JWT_ALGORITHMS:
        return {"keys": []}
    public_key = load_pem_public_key(JWT_VERIFICATION_KEY.encode("utf-8"))
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public_key))
    public_jwk.update(
        {
            "kid": JWT_KEY_ID,
            "use": "sig",
            "alg": JWT_ALGORITHM,
        }
    )
    return {"keys": [public_jwk]}


def get_identity_configuration() -> dict[str, Any]:
    base_url = str(settings.AUTH_PUBLIC_BASE_URL or "").strip().rstrip("/")
    return {
        "issuer": JWT_ISSUER,
        "jwks_uri": f"{base_url}/.well-known/jwks.json",
        "access_token_algorithms_supported": [JWT_ALGORITHM],
        "audiences": list(JWT_AUDIENCES),
        "asymmetric_signing_enabled": (JWT_ALGORITHM in ASYMMETRIC_JWT_ALGORITHMS),
    }
