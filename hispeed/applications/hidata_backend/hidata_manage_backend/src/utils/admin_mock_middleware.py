from __future__ import annotations

import logging
from typing import Any

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, RedirectResponse, Response

from applications.hidata_backend.hidata_manage_backend.src.config.runtime import (
    is_admin_mock_enabled,
)
from applications.hidata_backend.hidata_manage_backend.src.service.mock_data_service import (
    AdminMockDataService,
)

logger = logging.getLogger("hidata.manage.admin_mock")


class AdminMockMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if not is_admin_mock_enabled():
            return await call_next(request)

        path = request.url.path.rstrip("/") or "/"
        if not path.startswith("/api/admin/"):
            return await call_next(request)

        if path.startswith("/api/admin/logs/media/"):
            return RedirectResponse(
                "https://placehold.co/512x320/png?text=Mock",
                status_code=307,
            )

        payload: Any | None = None
        if request.method.upper() in {"POST", "PUT", "PATCH"}:
            try:
                payload = await request.json()
            except ValueError:
                payload = None

        result = AdminMockDataService.resolve(request.method, path, payload)
        if result is None:
            return await call_next(request)

        if request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            logger.info(
                "admin_mock_operation_succeeded",
                extra={
                    "request_method": request.method,
                    "request_path": path,
                    "client_ip": request.client.host if request.client else "",
                    "user_agent": request.headers.get("user-agent") or "",
                    "mock_payload": payload or {},
                    "mock_status_code": result.status_code,
                    "mock_message": result.message,
                },
            )

        return JSONResponse(
            status_code=result.status_code,
            content={
                "code": result.status_code,
                "success": 200 <= result.status_code < 400,
                "message": result.message,
                "data": result.data,
            },
        )
