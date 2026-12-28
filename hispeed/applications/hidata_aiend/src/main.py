from __future__ import annotations

import logging
import os

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from applications.hidata_aiend.src.config.settings import validate_runtime_settings

validate_runtime_settings()

from applications.shared.observability.request_logging import (
    RequestLoggingMiddleware,
)
from applications.shared.observability.logging_config import (
    configure_logging,
)

configure_logging("hidata_aiend")

from applications.hidata_aiend.src.controller.ark_asset_controller import (  # noqa: E402
    ark_asset_router,
)
from applications.hidata_aiend.src.controller.audio_controller import (  # noqa: E402
    audio_router,
)
from applications.hidata_aiend.src.controller.image_controller import (  # noqa: E402
    image_router,
)
from applications.hidata_aiend.src.controller.integration_controller import (  # noqa: E402
    integration_router,
)
from applications.hidata_aiend.src.controller.text_controller import (  # noqa: E402
    text_router,
)
from applications.hidata_aiend.src.controller.video_controller import (  # noqa: E402
    video_router,
)
from applications.hidata_aiend.src.utils.exception import (  # noqa: E402
    BusinessException,
    business_exception_handler,
    global_exception_handler,
    http_exception_handler,
    request_validation_exception_handler,
)

logger = logging.getLogger("hidata.aiend")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


app = FastAPI(
    title="AI Service",
    version="1.0.0",
    description="AI model capability service",
)
app.add_middleware(
    RequestLoggingMiddleware,
    service_name="hidata_aiend",
    slow_request_ms=_int_env("REQUEST_LOG_SLOW_MS", 1000),
)
app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)
app.include_router(image_router)
app.include_router(video_router)
app.include_router(audio_router)
app.include_router(text_router)
app.include_router(ark_asset_router)
app.include_router(integration_router)
from applications.hidata_aiend.src.controller.provider_job_controller import (
    provider_job_router,
)

app.include_router(provider_job_router)
from applications.hidata_aiend.src.controller.open_image_controller import router as open_image_router

app.include_router(open_image_router)
from applications.hidata_aiend.src.controller.model_readiness_controller import router as model_readiness_router

app.include_router(model_readiness_router)


@app.get("/", tags=["hidata_aiend module"])
def root() -> dict[str, str]:
    return {"message": "AI Service is running"}


@app.get("/health", tags=["hidata_aiend module"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["hidata_aiend module"])
def readiness() -> JSONResponse:
    from applications.hidata_aiend.src.config.env import get_env
    from applications.hidata_aiend.src.factory.model_registry import model_registry
    from applications.hidata_aiend.src.service.operational_health import (
        readiness_report,
    )

    report = readiness_report(
        model_registry, get_env("AIEND_REQUIRED_MODELS", ""), get_env
    )
    return JSONResponse(report, status_code=200 if report["status"] == "ready" else 503)


from applications.hidata_aiend.src.controller.planning_controller import planning_router
app.include_router(planning_router)


from applications.hidata_aiend.src.controller.open_media_routes import router as open_media_router
app.include_router(open_media_router)

if __name__ == "__main__":
    logger.info("hidata_aiend_starting", extra={"docs_url": "/docs"})
    uvicorn.run(
        "applications.hidata_aiend.src.main:app",
        host="127.0.0.1",
        port=8000,
    )
