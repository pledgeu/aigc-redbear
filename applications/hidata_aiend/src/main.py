from __future__ import annotations

import logging
import os

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from applications.hidata_aiend.src.config.runtime_settings import validate_runtime_settings

validate_runtime_settings()

from applications.shared.observability.request_logging import (
    RequestLoggingMiddleware,
)
from applications.shared.observability.logging_config import (
    configure_logging,
)

configure_logging("hidata_aiend")

from applications.hidata_aiend.src.controller.hispeed_catalog_controller import router as hispeed_router
from applications.hidata_aiend.src.controller.integration_controller import integration_router
from applications.hidata_aiend.src.controller.planning_controller import planning_router
from applications.hidata_aiend.src.controller.provider_job_controller import provider_job_router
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
app.include_router(integration_router)
app.include_router(hispeed_router)
app.include_router(provider_job_router)
app.include_router(planning_router)


# Preserve the existing internal URL contracts without invoking any legacy
# adapters. All paid HiSpeed calls go through a quote and a durable task.
@app.post("/hidata_aiend_image/generate", include_in_schema=False)
@app.post("/hidata_aiend_video/generate", include_in_schema=False)
@app.post("/hidata_aiend_text/generate", include_in_schema=False)
@app.post("/hidata_aiend_audio/generate", include_in_schema=False)
@app.api_route("/hidata_aiend_ark_assets/{operation:path}", methods=["POST", "GET"], include_in_schema=False)
def unavailable_generation():
    raise BusinessException("当前应用尚未接入此生成方式，请从可用模型目录创建任务", 503)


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


if __name__ == "__main__":
    logger.info("hidata_aiend_starting", extra={"docs_url": "/docs"})
    uvicorn.run(
        "applications.hidata_aiend.src.main:app",
        host="127.0.0.1",
        port=8000,
    )
