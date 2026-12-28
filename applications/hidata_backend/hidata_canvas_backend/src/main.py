import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from applications.hidata_backend.hidata_canvas_backend.src.client.common_backend_client import (
    CommonBackendClient,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import (
    setup_django,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
    validate_runtime_settings,
)
from applications.shared.observability.logging_config import configure_logging

configure_logging("hidata_canvas_backend")
validate_runtime_settings()
setup_django()

from applications.hidata_backend.hidata_canvas_backend.src.controller.canvas_controller import (  # noqa: E402
    canvas_router,
)
from applications.hidata_backend.hidata_canvas_backend.src.controller.project_review_controller import project_review_router  # noqa: E402
from applications.hidata_backend.hidata_canvas_backend.src.controller.integration_controller import (  # noqa: E402
    integration_router,
)
from applications.hidata_backend.hidata_canvas_backend.src.controller.upload_controller import (  # noqa: E402
    upload_router,
)
from applications.hidata_backend.hidata_canvas_backend.src.middleware.security import (  # noqa: E402
    SecurityMiddleware,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
    business_exception_handler,
    global_exception_handler,
    http_exception_handler,
)
from applications.shared.observability.request_logging import (  # noqa: E402
    RequestLoggingMiddleware,
)


def _cors_origins() -> list[str]:
    return [
        value.strip().rstrip("/")
        for value in str(settings.CORS_ALLOWED_ORIGINS or "").split(",")
        if value.strip()
    ]


logger = logging.getLogger("hidata.canvas")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        logger.warning(
            "invalid_int_env",
            extra={"env_name": name, "env_value": os.getenv(name), "default": default},
        )
        return default


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    CommonBackendClient.close()


app = FastAPI(
    title="Canvas Backend",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityMiddleware)
app.add_middleware(
    RequestLoggingMiddleware,
    service_name="hidata_canvas_backend",
    slow_request_ms=_int_env("REQUEST_LOG_SLOW_MS", 1000),
)
app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)
app.include_router(upload_router)
app.include_router(integration_router)
app.include_router(canvas_router)
app.include_router(project_review_router)


@app.get("/", tags=["hidata_canvas_backend模块"])
def root():
    return {"message": "Canvas Backend is running"}


@app.get("/health", tags=["hidata_canvas_backend模块"])
def health():
    return {"status": "ok", "service": "hidata_canvas_backend", "port": 8002}


if __name__ == "__main__":
    uvicorn.run(
        "applications.hidata_backend.hidata_canvas_backend.src.main:app",
        host=str(settings.SERVICE_HOST or "127.0.0.1"),
        port=int(settings.SERVICE_PORT or "8002"),
    )
