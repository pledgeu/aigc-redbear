"""WaveSpeed-shaped media facade for HiSpeed customer Keys."""
import asyncio
from datetime import datetime, timezone
import logging
import os
import time
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Path, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from .inference_route import InferenceRoute
from fastapi.encoders import jsonable_encoder
from fastapi.openapi.utils import get_openapi
from starlette.concurrency import run_in_threadpool

from ..config.django_config import django_db_connection
from ..service import open_compat_service as service, open_prediction_history as history
from ..service.open_platform_timing import REQUEST_STARTED_AT
from ..utils.exception import BusinessException
from ..utils.logging_config import current_request_id
from .open_platform_controller import by_key

logger = logging.getLogger("hidata.common.open_compat")


class CompatRoute(InferenceRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle(request):
            request.state.compat_started_at = time.monotonic()
            token = REQUEST_STARTED_AT.set(datetime.now(timezone.utc))
            try:
                from ..service.open_inference_edge import check_peer
                await check_peer(request)
                return await handler(request)
            except service.native.OpenError as error:
                status, message, code = error.status, error.message, error.code
                retry_after = getattr(error, "retry_after", 60)
            except RequestValidationError:
                status, message, code, retry_after = 422, "请求缺失或不符合模型定义", "invalid_request", 60
            except BusinessException as error:
                status, message, code, retry_after = error.status_code, "输入、权限或余额不符合要求", "request_rejected", getattr(error, "retry_after", 60)
            except Exception as error:
                logger.error("compat_request_failed", extra={"exception_type": type(error).__name__})
                status, message, code, retry_after = 500, "服务暂不可用，请凭请求号联系支持", "internal_error", 60
            finally:
                REQUEST_STARTED_AT.reset(token)
            headers = {"Cache-Control": "private, no-store"}
            if status >= 500 and "model_path" in request.path_params and request.method == "POST" and not request.headers.get("Idempotency-Key"):
                headers["x-should-retry"] = "false"
            if status == 429:
                headers["Retry-After"] = str(retry_after)
            if status == 401:
                headers["WWW-Authenticate"] = "Bearer"
            recovery = None
            accepted = getattr(request.state, 'compat_task', None)
            if accepted:
                headers['x-should-retry'] = 'false'
                recovery = {'id': accepted['task_id'], 'model': service.alias(accepted['model']),
                            'status': service.STATUS[accepted['status']], 'outputs': [],
                            'status_url': accepted['status_url'],
                            'urls': {'get': str(request.base_url).rstrip('/') + request_prefix(request)
                                     + '/predictions/' + accepted['task_id'] + '/result'}}
            return JSONResponse(status_code=status, headers=headers,
                content={"code": status, "message": message, "data": recovery,
                         "error": {"code": code, "request_id": current_request_id()}})
        return handle


router = APIRouter(route_class=CompatRoute, tags=["HiSpeed Open API"])


def request_prefix(request):
    return service.SDK_PREFIX if request.url.path.startswith(service.SDK_PREFIX + '/') else service.PREFIX


def envelope(data, *, polling=False):
    return JSONResponse(content=jsonable_encoder({"code": 200, "message": "success", "data": data}),
        headers={"Cache-Control": "private, no-store", **({"Retry-After": "2"} if polling else {})})


def sync_wait_seconds():
    try:
        seconds = float(os.environ.get("HISPEED_COMPAT_SYNC_WAIT_SECONDS", "20"))
        return seconds if 0 <= seconds <= 30 else 20
    except ValueError:
        return 20


@router.get("/openapi.json", include_in_schema=False)
def openapi():
    spec = get_openapi(title="HiSpeed Media API", version="1.0.0", routes=router.routes,
        description=("Use a HiSpeed Bearer Key and this API base URL. Model IDs are hispeed/{public_id}. "
            "This is a media protocol compatibility facade; billing is in HiSpeed POINTS, not USD. "
            "POST /model/price requires an input object for an actual quote; base_price is null. "
            "Per-request webhook/standard_webhook is unsupported (422); use application callbacks or poll. "
            "Sync/Base64 options conflict with enabled application callbacks. Sync waiting is bounded to at most 30 seconds; "
            "timeout code 5004 preserves the original task and billing. Use /media/upload/binary for multipart files or /media/uploads for a private PUT ticket; use its exact headers "
            "and download_url as model input. Only HiSpeed upload URLs are accepted as media inputs. "
            "Model discovery exports full parameter input_schema. request_schema covers form fields; the server validates "
            "extracted parameters against input_schema after applying defaults. "
            "Base64 rules: bare Base64 per output, per-file 64 MiB limit, URL fallback after 24 hours, "
            "one conversion per task at a time, five successful polling conversions per task/hour (sync response excluded). "
            "Additional HiSpeed resource policies: aggregate raw bytes 64 MiB per response, one process conversion slot, "
            "25-second batch/10-second output conversion budgets; excess outputs fall back to 5-minute scoped URLs."))
    return JSONResponse(content=spec, headers={"Cache-Control": "public, max-age=300"})


@router.get("/models")
def models(request: Request, caller=Depends(by_key)):
    return envelope(service.models(caller, str(request.base_url).rstrip("/"), prefix=request_prefix(request)))


@router.post("/model/price")
def price(body: dict = Body(...), caller=Depends(by_key)):
    return envelope(service.price(caller, body))


@router.get("/media/{task_id}/{file_id}", response_class=StreamingResponse, include_in_schema=False)
def media(task_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")],
          file_id: Annotated[int, Path(gt=0)], token: Annotated[str, Query(min_length=1, max_length=2048)],
          range_header: Annotated[str | None, Header(alias="Range")] = None):
    return service.ticket_download(token, task_id, file_id, range_header)


@router.post("/predictions")
def predictions(request: Request, body: history.Page, caller=Depends(by_key)):
    return envelope(history.history(caller, body, str(request.base_url).rstrip("/") + request_prefix(request)))


@router.post("/predictions/scroll")
def scroll(request: Request, body: history.Scroll, caller=Depends(by_key)):
    return envelope(history.history(caller, body, str(request.base_url).rstrip("/") + request_prefix(request)))


@router.get("/predictions/{task_id}/result")
async def result(request: Request, task_id: Annotated[str, Path(min_length=1, max_length=64)], caller=Depends(by_key)):
    task, options = await run_in_threadpool(service.get, caller, task_id)
    data = await asyncio.wait_for(service.prediction(caller, task, options, str(request.base_url).rstrip("/"), prefix=request_prefix(request)), timeout=35)
    return envelope(data, polling=task["status"] in {"queued", "running"})


@router.post("/media/upload/binary")
@django_db_connection
def upload_binary(request: Request, file: UploadFile, caller=Depends(by_key)):
    """Accept the multipart upload format used by WaveSpeed Python 1.0.9."""
    base = str(request.base_url).rstrip("/") + request_prefix(request)
    return envelope(service.upload_binary(caller, file, base))


@router.get("/media/inputs/{file_id}/content", response_class=StreamingResponse, include_in_schema=False)
@django_db_connection
def input_content(file_id: Annotated[int, Path(gt=0)], token: Annotated[str, Query(min_length=1, max_length=2048)],
                  range_header: Annotated[str | None, Header(alias="Range")] = None):
    from ..service.open_platform_files import stream_file
    record = service.binary_record(file_id, token)
    response = stream_file(record, range_header)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/media/uploads")
@django_db_connection
def create_upload(request: Request, body: dict = Body(...), caller=Depends(by_key)):
    from ..service.open_upload_service import create_upload
    if set(body) - {"filename", "size", "content_type"}:
        raise service.native.OpenError(422, "invalid_request", "上传参数无效")
    ticket = create_upload(caller, body.get("filename"), body.get("size"), body.get("content_type"))
    for field in ("download_url", "complete_url"):
        if isinstance(ticket.get(field), str) and ticket[field].startswith("/"):
            ticket[field] = str(request.base_url).rstrip("/") + ticket[field]
    return envelope(ticket)


@router.post("/{model_path:path}")
async def submit(request: Request, model_path: str, body: dict = Body(...), caller=Depends(by_key),
                 idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128,
                     pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")] = None):
    if request.query_params:
        if any(name in request.query_params for name in ("webhook", "standard_webhook")):
            raise service.native.OpenError(422, "request_webhook_not_supported", "逐请求 Webhook 尚未开放，请使用应用级回调或轮询")
        raise service.native.OpenError(422, "invalid_request", "提交路径包含未支持的查询选项")
    task, options = await run_in_threadpool(service.create, caller, model_path, body, idempotency_key)
    request.state.compat_task = task
    timed_out = False
    if options["enable_sync_mode"]:
        deadline = request.state.compat_started_at + sync_wait_seconds()
        while task["status"] in {"queued", "running"}:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or await request.is_disconnected():
                timed_out = True
                break
            task, _ = await run_in_threadpool(service.get, caller, task["task_id"])
            remaining = deadline - time.monotonic()
            if task["status"] in {"queued", "running"} and remaining > 0:
                await asyncio.sleep(min(1, remaining))
    request.state.compat_task = task
    data = await asyncio.wait_for(service.prediction(caller, task, options, str(request.base_url).rstrip("/"),
        count_conversion=False, sync_timed_out=timed_out, prefix=request_prefix(request)), timeout=35)
    return envelope(data, polling=task["status"] in {"queued", "running"})


# Both URL layouts share the same handlers, authentication and paid task ledger.
# WaveSpeed SDKs append /api/v3 to their configured base URL.
media_routes = router
router = APIRouter()
router.include_router(media_routes, prefix=service.PREFIX)
router.include_router(media_routes, prefix=service.SDK_PREFIX)
