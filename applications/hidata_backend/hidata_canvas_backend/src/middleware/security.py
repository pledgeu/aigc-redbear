import hmac

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _allowed_origins() -> set[str]:
    return {
        value.strip().rstrip("/")
        for value in str(settings.CORS_ALLOWED_ORIGINS or "").split(",")
        if value.strip()
    }


def _allowed_request_origin(request: Request, origin: str) -> bool:
    normalized = origin.strip().rstrip("/")
    return normalized in _allowed_origins() or hmac.compare_digest(
        normalized, str(request.base_url).rstrip("/")
    )


def _secure(response: Response) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers.setdefault("Cache-Control", "no-store")


class SecurityMiddleware(BaseHTTPMiddleware):
    """Enforce origin and double-submit CSRF checks for cookie sessions."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin and not _allowed_request_origin(request, origin):
                response = JSONResponse(
                    status_code=403,
                    content={
                        "code": 403,
                        "success": False,
                        "message": "请求来源不受信任",
                        "data": None,
                    },
                )
                _secure(response)
                return response

            cookie_name = str(settings.JWT_COOKIE_NAME or "access_token")
            if request.cookies.get(cookie_name):
                cookie_token = request.cookies.get("csrf_token", "")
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
                    _secure(response)
                    return response

        response = await call_next(request)
        _secure(response)
        return response
