"""HiSpeed API entrypoint; no dependency on the HiData gateway or other apps."""
from contextlib import asynccontextmanager
import asyncio
import os

from anyio.to_thread import current_default_thread_limiter
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from applications.shared.observability.request_logging import RequestLoggingMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from applications.hidata_backend.hidata_common_backend.src.config.django_config import ReuseAPIConnections, setup_django
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings, validate_runtime_settings
from applications.hidata_backend.hidata_common_backend.src.config.payment_client import validate_standalone_payment_urls
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import configure_logging

configure_logging("hispeed_backend")
validate_runtime_settings()
validate_standalone_payment_urls(settings)
setup_django(standalone_api=True)

from applications.hidata_backend.hidata_common_backend.src.middleware.security import SecurityMiddleware
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException, business_exception_handler, global_exception_handler,
    http_exception_handler, request_validation_exception_handler,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import redis_util
from applications.hidata_backend.hidata_common_backend.src.controller.auth_controller import auth_router
from applications.hidata_backend.hidata_common_backend.src.controller.billing_controller import billing_router
from applications.hidata_backend.hidata_common_backend.src.controller.orders_controller import orders_router
from applications.hidata_backend.hidata_common_backend.src.controller.referral_controller import personal_coupons
from applications.hidata_backend.hidata_common_backend.src.controller.files_controller import files_router
from applications.hidata_backend.hidata_common_backend.src.controller.upload_controller import upload_router
from applications.hidata_backend.hidata_common_backend.src.controller.open_platform_controller import developer_router, public_router
from applications.hidata_backend.hidata_common_backend.src.controller.open_upload_controller import router as open_upload_router, developer_router as developer_upload_router
from applications.hidata_backend.hidata_common_backend.src.controller.open_compat_controller import router as compat_router


def _thread_limit():
    count = int(os.environ.get("HISPEED_API_THREADS", "24"))
    if not 1 <= count <= 40:
        raise ValueError("HISPEED_API_THREADS must be between 1 and 40")
    return count


@asynccontextmanager
async def lifespan(app):
    limit = _thread_limit()
    await asyncio.to_thread(redis_util.ping)
    limiter = current_default_thread_limiter()
    previous = limiter.total_tokens
    limiter.total_tokens = min(previous, limit)
    app.state.readiness = None
    app.state.draining = False
    try:
        yield
    finally:
        app.state.draining = True
        limiter.total_tokens = previous
        await asyncio.to_thread(redis_util.close)


app = FastAPI(title="HiSpeed API", version="1.0.0", lifespan=lifespan)
if os.environ.get("HISPEED_DB_REUSE", "1") == "1":
    app.add_middleware(ReuseAPIConnections)
app.add_middleware(CORSMiddleware,
    allow_origins=[s.strip() for s in (settings.CORS_ALLOWED_ORIGINS or "").split(",") if s.strip()],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After", "Idempotency-Key", "X-HiSpeed-Task-ID", "X-HiSpeed-Status-URL"])
app.add_middleware(SecurityMiddleware)
app.add_middleware(RequestLoggingMiddleware, service_name="hispeed_backend")
for cls, handler in ((BusinessException, business_exception_handler),
                     (HTTPException, http_exception_handler),
                     (RequestValidationError, request_validation_exception_handler),
                     (Exception, global_exception_handler)):
    app.add_exception_handler(cls, handler)
for router in (auth_router, billing_router, orders_router, files_router, upload_router,
               public_router, developer_router, open_upload_router, developer_upload_router, compat_router):
    app.include_router(router)
app.add_api_route("/api/referral/personal/coupons", personal_coupons, methods=["GET"])


@app.get("/health")
def health():
    from django.db import connection, connections, transaction
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            if connection.vendor == "postgresql":
                cursor.execute("SET LOCAL statement_timeout = '2s'")
            cursor.execute("SELECT 1 FROM open_applications LIMIT 1")
    finally:
        connections.close_all()
    if not redis_util.ping():
        raise RuntimeError("Cache unavailable")
    return {"status": "ok", "service": "hispeed"}


@app.get("/live", include_in_schema=False)
async def live():
    return {"status": "ok"}


def _probe():
    try:
        return health()
    except Exception:
        return None  # Never expose infrastructure addresses or exception text.


@app.get("/ready", include_in_schema=False)
async def ready(request: Request):
    headers = {"Cache-Control": "no-store"}
    state = request.app.state
    if not getattr(state, "draining", False):
        # Probes do not wait behind synchronous API calls. A timed-out check
        # continues to own the one slot until the underlying I/O returns.
        check = getattr(state, "readiness", None)
        if check is None or check.done():
            check = state.readiness = asyncio.create_task(asyncio.to_thread(_probe))
        try:
            result = await asyncio.wait_for(asyncio.shield(check), timeout=3)
        except TimeoutError:
            result = None
        if result and not getattr(state, "draining", False):
            return JSONResponse(result, headers=headers)
    return JSONResponse({"status": "unavailable"}, status_code=503, headers=headers)
