import hmac

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from ..utils.auth_cookie import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_EXEMPT_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
}
DOCS_PATH_PREFIXES = ("/docs", "/redoc")


def _allowed_origins() -> set[str]:
    return {
        value.strip().rstrip("/")
        for value in (settings.CORS_ALLOWED_ORIGINS or "").split(",")
        if value.strip()
    }


def _is_allowed_request_origin(request: Request, origin: str) -> bool:
    """允许配置白名单来源以及当前请求自身的严格同源来源。"""
    normalized_origin = origin.strip().rstrip("/")
    if normalized_origin in _allowed_origins():
        return True

    request_origin = str(request.base_url).rstrip("/")
    return hmac.compare_digest(normalized_origin, request_origin)


def apply_security_headers(response: Response, request_path: str = "") -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    # Signed media URLs must never become referrers, even to the same origin.
    if response.headers.get("Referrer-Policy") != "no-referrer":
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=(), "
        "browsing-topics=()"
    )
    if request_path.startswith(DOCS_PATH_PREFIXES):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data: https://fastapi.tiangolo.com; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'"
        )
    else:
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'"
        )
    response.headers.setdefault("Cache-Control", "no-store")

    if settings.COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains; preload"
        )


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin and not _is_allowed_request_origin(request, origin):
                response = JSONResponse(
                    status_code=403,
                    content={
                        "code": 403,
                        "success": False,
                        "message": "请求来源不受信任",
                        "data": None,
                    },
                )
                apply_security_headers(response, request.url.path)
                return response

            if (
                request.cookies.get(ACCESS_COOKIE)
                or request.cookies.get(REFRESH_COOKIE)
            ) and request.url.path not in CSRF_EXEMPT_PATHS:
                cookie_token = request.cookies.get(CSRF_COOKIE, "")
                header_token = request.headers.get("x-csrf-token", "")
                if (
                    not cookie_token
                    or not header_token
                    or not hmac.compare_digest(cookie_token, header_token)
                ):
                    response = JSONResponse(
                        status_code=403,
                        content={
                            "code": 403,
                            "success": False,
                            "message": "CSRF 校验失败",
                            "data": None,
                        },
                    )
                    apply_security_headers(response, request.url.path)
                    return response

        response = await call_next(request)
        apply_security_headers(response, request.url.path)
        return response
