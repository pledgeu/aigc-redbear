from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)


class ApiLifecycleMiddleware(BaseHTTPMiddleware):
    """Expose the active API contract version."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-API-Version"] = settings.API_VERSION
        return response
