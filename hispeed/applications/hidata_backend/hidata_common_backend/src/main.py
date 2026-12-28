from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
    validate_runtime_settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    configure_logging,
)

configure_logging("hidata_common_backend")
validate_runtime_settings()

# 必须先初始化 Django，再导入使用 Django 模型的模块。
setup_django()

from applications.hidata_backend.hidata_common_backend.src.controller.channel_controller import (
    channel_router,
)  # noqa: E402
from applications.hidata_backend.hidata_common_backend.src.controller.showcase_controller import (
    showcase_router,
)  # noqa: E402
from applications.hidata_backend.hidata_common_backend.src.config.celery_client import (  # noqa: E402
    validate_celery_runtime,
)
from applications.hidata_backend.hidata_common_backend.src.controller.ai_controller import (  # noqa: E402
    ai_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.ark_portrait_asset_controller import (  # noqa: E402
    ark_portrait_asset_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.assets_controller import (  # noqa: E402
    assets_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.auth_controller import (  # noqa: E402
    auth_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.billing_controller import (  # noqa: E402
    billing_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.files_controller import (  # noqa: E402
    files_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.generation_controller import (  # noqa: E402
    generation_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.identity_controller import (  # noqa: E402
    identity_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.integration_controller import (  # noqa: E402
    integration_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.internal_media_controller import (  # noqa: E402
    internal_media_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.orders_controller import (  # noqa: E402
    orders_router,
)
from applications.hidata_backend.hidata_common_backend.src.controller.project_review_controller import (
    project_review_router,
)  # noqa: E402
from applications.hidata_backend.hidata_common_backend.src.controller.upload_controller import (  # noqa: E402
    upload_router,
)
from applications.hidata_backend.hidata_common_backend.src.middleware.api_lifecycle import (  # noqa: E402
    ApiLifecycleMiddleware,
)
from applications.hidata_backend.hidata_common_backend.src.middleware.request_logging import (  # noqa: E402
    RequestLoggingMiddleware,
)
from applications.hidata_backend.hidata_common_backend.src.middleware.security import (  # noqa: E402
    SecurityMiddleware,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
    business_exception_handler,
    global_exception_handler,
    http_exception_handler,
    request_validation_exception_handler,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (  # noqa: E402
    RedisUtilError,
    redis_util,
)
from applications.hidata_backend.hidata_common_backend.src.utils.swagger_docs import (  # noqa: E402
    build_csrf_swagger_ui_html,
)

logger = logging.getLogger("hidata.common")


def parse_cors_allowed_origins(raw_value: str | None) -> list[str]:
    """解析逗号分隔的 CORS Origin 白名单。"""
    origins = [
        origin.strip().rstrip("/")
        for origin in (raw_value or "").split(",")
        if origin.strip()
    ]
    origins = list(dict.fromkeys(origins))

    if "*" in origins:
        raise RuntimeError("CORS_ALLOWED_ORIGINS 不能使用通配符")

    invalid_origins = [
        origin
        for origin in origins
        if not origin.startswith(
            (
                "http://",
                "https://",
            )
        )
    ]
    if invalid_origins:
        raise RuntimeError("CORS_ALLOWED_ORIGINS 包含无效地址")
    return origins


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        logger.warning(
            "invalid_int_env",
            extra={"env_name": name, "env_value": os.getenv(name), "default": default},
        )
        return default


cors_allowed_origins = parse_cors_allowed_origins(settings.CORS_ALLOWED_ORIGINS)
validate_celery_runtime()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """管理公共后端应用生命周期。"""
    try:
        await asyncio.to_thread(redis_util.ping)
    except RedisUtilError:
        logger.warning("redis_unavailable_on_startup")

    try:
        yield
    finally:
        await asyncio.to_thread(redis_util.close)


app = FastAPI(
    title="Common Backend",
    version="1.0.0",
    description="公共后端服务",
    lifespan=lifespan,
    docs_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    max_age=600,
)
app.add_middleware(SecurityMiddleware)
app.add_middleware(ApiLifecycleMiddleware)
app.add_middleware(
    RequestLoggingMiddleware,
    service_name="hidata_common_backend",
    slow_request_ms=_int_env("REQUEST_LOG_SLOW_MS", 1000),
)

app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(
    RequestValidationError,
    request_validation_exception_handler,
)
app.add_exception_handler(Exception, global_exception_handler)

app.include_router(channel_router)
app.include_router(showcase_router)
app.include_router(auth_router)
app.include_router(identity_router)
app.include_router(upload_router)
app.include_router(billing_router)
app.include_router(ai_router)
app.include_router(files_router)
app.include_router(generation_router)
from applications.hidata_backend.hidata_common_backend.src.controller.open_platform_controller import developer_router, public_router
app.include_router(public_router)
app.include_router(developer_router)
from applications.hidata_backend.hidata_common_backend.src.controller.open_upload_controller import router as open_upload_router, developer_router as developer_upload_router
app.include_router(open_upload_router)
app.include_router(developer_upload_router)
from applications.hidata_backend.hidata_common_backend.src.controller.open_compat_controller import router as open_compat_router
app.include_router(open_compat_router)
from applications.hidata_backend.hidata_common_backend.src.controller.frontend_workspace_controller import frontend_workspace_router
app.include_router(frontend_workspace_router)
app.include_router(orders_router)
app.include_router(project_review_router)
app.include_router(assets_router)
app.include_router(ark_portrait_asset_router)
app.include_router(integration_router)
app.include_router(internal_media_router)
from applications.hidata_backend.hidata_common_backend.src.controller.referral_controller import (
    referral_router,
)

from applications.hidata_backend.hidata_common_backend.src.controller.system_controller import contact_router
from applications.hidata_backend.hidata_common_backend.src.controller.support_controller import router as support_router
from applications.hidata_backend.hidata_common_backend.src.controller.group_controller import router as group_router

app.include_router(referral_router)
app.include_router(contact_router)
app.include_router(support_router)
app.include_router(group_router)


@app.get("/docs", include_in_schema=False)
def swagger_ui():
    """提供自动携带 CSRF 请求头的调试文档。"""
    return build_csrf_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} - Swagger UI",
        oauth2_redirect_url=app.swagger_ui_oauth2_redirect_url,
    )


@app.get("/", tags=["hidata_common_backend模块"])
def root():
    return {"message": "Common Backend is running"}


@app.get("/health", tags=["hidata_common_backend模块"])
def health():
    """检查 backend 和 Redis 运行状态。"""
    try:
        redis_connected = redis_util.ping()
    except RedisUtilError:
        redis_connected = False

    return {
        "status": "ok" if redis_connected else "degraded",
        "components": {
            "backend": "ok",
            "redis": "ok" if redis_connected else "unavailable",
            "generation_queue": "ok" if redis_connected else "pending_recovery",
        },
    }


from applications.hidata_backend.hidata_common_backend.src.controller.media_controller import media_router
app.include_router(media_router)

from applications.hidata_backend.hidata_common_backend.src.controller.media_name_controller import media_name_router
app.include_router(media_name_router)

if __name__ == "__main__":
    logger.info("hidata_common_backend_starting", extra={"docs_url": "/docs"})
    uvicorn.run(
        "applications.hidata_backend.hidata_common_backend.src.main:app",
        host="127.0.0.1",
        port=8001,
        # reload=True
    )
