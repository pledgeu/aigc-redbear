from __future__ import annotations

import logging
import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)
from applications.shared.observability.request_logging import (
    RequestLoggingMiddleware,
)
from applications.hidata_backend.hidata_common_backend.src.middleware.security import (
    SecurityMiddleware,
)
from applications.shared.observability.logging_config import (
    configure_logging,
    current_request_id,
)

MANAGE_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(MANAGE_ROOT / ".env", override=False)
from applications.hidata_backend.hidata_manage_backend.src.config.runtime import (
    validate_runtime_settings,
)

validate_runtime_settings()
configure_logging("hidata_manage_backend")
setup_django()

from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.controller import (
    admin_routers,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import error_response
from applications.hidata_backend.hidata_manage_backend.src.utils.admin_mock_middleware import (
    AdminMockMiddleware,
)

app = FastAPI(title="Admin Backend", version="2.2.0")
logger = logging.getLogger("hidata.manage")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        logger.warning(
            "invalid_int_env",
            extra={"env_name": name, "env_value": os.getenv(name), "default": default},
        )
        return default


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5177",
        "http://localhost:5177",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:5174",
        "http://localhost:5174",
        *(
            origin.strip().rstrip("/")
            for origin in os.getenv("ADMIN_CORS_ALLOWED_ORIGINS", "").split(",")
            if origin.strip().startswith("https://")
        ),
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityMiddleware)
app.add_middleware(AdminMockMiddleware)
app.add_middleware(
    RequestLoggingMiddleware,
    service_name="hidata_manage_backend",
    slow_request_ms=_int_env("REQUEST_LOG_SLOW_MS", 1000),
)

for router in admin_routers:
    app.include_router(router)


@app.exception_handler(HTTPException)
def http_exception_handler(_, exc: HTTPException):
    logger.warning(
        "http_exception",
        extra={
            "request_id": current_request_id(),
            "status_code": exc.status_code,
            "detail": exc.detail,
        },
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(str(exc.detail), exc.status_code).model_dump(),
    )


@app.exception_handler(RequestValidationError)
def validation_exception_handler(request: Request, exc: RequestValidationError):
    # Validation failures can contain passwords, including an entire request
    # body on model-level errors. Log only the field name and error category.
    errors = [{"loc": item.get("loc"), "type": item.get("type")} for item in exc.errors()]
    logger.warning(
        "request_validation_failed",
        extra={
            "request_id": current_request_id(),
            "status_code": 422,
            "errors": errors,
        },
    )
    message = (exc.errors()[0] if exc.errors() else {}).get("msg", "请求参数错误")
    return JSONResponse(
        status_code=422,
        content=error_response(message, 422).model_dump(),
    )


@app.exception_handler(BusinessException)
def business_exception_handler(_, exc: BusinessException):
    logger.warning(
        "business_exception",
        extra={
            "request_id": current_request_id(),
            "status_code": exc.status_code,
            "error_code": exc.code,
            "detail": exc.message,
        },
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(
            exc.message,
            exc.code,
        ).model_dump(),
    )


if __name__ == "__main__":
    uvicorn.run("hidata_manage_backend.src.main:app", host="0.0.0.0", port=8005)
