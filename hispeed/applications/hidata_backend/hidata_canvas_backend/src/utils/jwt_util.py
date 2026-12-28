from __future__ import annotations

from typing import Any

import jwt
from fastapi import HTTPException, Request, status

from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)

JWT_ALGORITHM = settings.JWT_ALGORITHM or "HS256"
SYMMETRIC_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}
ASYMMETRIC_JWT_ALGORITHMS = {"RS256", "RS384", "RS512"}
ALLOWED_JWT_ALGORITHMS = SYMMETRIC_JWT_ALGORITHMS | ASYMMETRIC_JWT_ALGORITHMS
if JWT_ALGORITHM not in ALLOWED_JWT_ALGORITHMS:
    raise RuntimeError("JWT_ALGORITHM 配置不受支持")


def _normalize_pem(value: str | None) -> str:
    return str(value or "").strip().replace("\\n", "\n")


JWT_KEY_ID = str(settings.JWT_KEY_ID or "hidata-common-1").strip()
if JWT_ALGORITHM in ASYMMETRIC_JWT_ALGORITHMS:
    JWT_VERIFICATION_KEY = _normalize_pem(settings.JWT_PUBLIC_KEY)
    if not JWT_VERIFICATION_KEY or not JWT_KEY_ID:
        raise RuntimeError("RS JWT 必须配置 JWT_PUBLIC_KEY 和 JWT_KEY_ID")
else:
    JWT_SECRET = settings.JWT_SECRET
    if not JWT_SECRET:
        raise RuntimeError("环境变量 JWT_SECRET 未配置")
    if len(JWT_SECRET.encode("utf-8")) < 32:
        raise RuntimeError("JWT_SECRET 长度不能小于 32 字节")
    JWT_VERIFICATION_KEY = JWT_SECRET

JWT_ISSUER = str(settings.JWT_ISSUER or "hidata-common").strip()
JWT_AUDIENCE = str(settings.JWT_AUDIENCE or "hidata_canvas_backend").strip()
JWT_LEGACY_CLAIMS_ALLOWED = bool(settings.JWT_LEGACY_CLAIMS_ALLOWED)
if not JWT_ISSUER or not JWT_AUDIENCE:
    raise RuntimeError("JWT issuer/audience 配置无效")

REQUIRED_ACCESS_CLAIMS = ("sub", "iat", "exp", "iss", "aud", "jti", "token_use")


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
    """Validate a Common-issued access token locally for Canvas Backend."""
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
        from applications.hidata_backend.shared.auth.session_introspection import (
            validate_remote_session,
        )

        validate_remote_session(token, payload, settings.HIDATA_COMMON_BACKEND_URL)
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


def get_current_user_id(request: Request) -> int:
    cookie_name = settings.JWT_COOKIE_NAME or "access_token"
    access_token = request.cookies.get(cookie_name)
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录",
        )
    return get_user_id_from_token(access_token)
