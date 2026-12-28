import asyncio
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Path, Query, Request, Response, UploadFile
from fastapi.openapi.utils import get_openapi
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool

from ..config.django_config import django_db_connection
from ..schema.open_platform_schema import (
    ApplicationFileList, GenerationList, GenerationRequest, NamedResource, KeyCreate, KeyEdit, PublicGeneration, PublicId,
    PublicModel, PublicModelList, OpenAIModelList, PublicOpenAIModel, PublicStatus, Quote, UploadedFile, Usage, WebhookSettings, GenerationArchive,
)
from ..service import open_platform_service as service
from ..service import open_webhook_service as webhooks
from ..service.open_platform_files import upload
from ..utils.jwt_util import get_current_user_id
from .open_platform_route import PlatformRoute

bearer = HTTPBearer(auto_error=False, scheme_name="ApiKey", description="来自 HiSpeed 应用控制台的 API Key")


@django_db_connection
def by_key(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    return _authenticate_key(request, credentials)


def _authenticate_key(request, credentials):
    from ..service.open_inference_edge import check_identity
    caller = service.authenticate(credentials.credentials if credentials else "")
    if request.method not in ("GET", "HEAD") and request.scope["route"].name not in {
        "quote", "price", "predictions", "scroll",
    }:
        service.access.require_write(caller)
    return check_identity(request, caller)


async def _poll_credentials(request: Request, credentials=Depends(bearer)):
    # Preserve authentication precedence on an invalid path. Valid requests
    # authenticate and read the task in the same synchronous DB scope.
    if not 1 <= len(request.path_params["task_id"]) <= 64:
        await run_in_threadpool(by_key, request, credentials)
    return credentials


@django_db_connection
def by_session(user_id: int = Depends(get_current_user_id)):
    service.GenerateService._validate_active_user(user_id)
    from ..service.open_console_access import require_console_access
    require_console_access(user_id)
    return user_id


@django_db_connection
def by_app(request: Request, app_id: UUID, user_id: int = Depends(get_current_user_id)):
    from ..service.open_inference_edge import check_identity
    return check_identity(request, service.owned_app(user_id, app_id))


def seedance_routes(caller_dependency):
    router = APIRouter(route_class=PlatformRoute)

    from applications.hidata_backend.shared.providers import dreamkey

    @router.post("/contents/generations/tasks", status_code=200, openapi_extra={"requestBody": {
        "required": True, "content": {"application/json": {"schema": dreamkey.official_schema()}}}})
    async def seedance_create(request: Request, caller=Depends(caller_dependency),
            idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128,
                pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")] = None):
        """Seedance 2.5：官方 content、URL/Base64；返回 HiSpeed 任务号。"""
        from starlette.concurrency import run_in_threadpool
        from ..service import seedance_service
        from ..service.seedance_inputs import MAX_REQUEST_BYTES
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_REQUEST_BYTES:
                raise service.OpenError(413, "request_too_large", "请求体不得超过 64 MiB")
        import json
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise service.OpenError(422, "invalid_request", "请求体须为 JSON 对象") from None
        result = await run_in_threadpool(django_db_connection(seedance_service.create), caller, body, idempotency_key)
        if request.url.path.startswith("/api/v3/"):
            return {"id": result["task_id"]}
        return {"id": result["task_id"], "status": result["status"], "status_url": result["status_url"],
            "quoted_points": result["quoted_points"]}

    @router.get("/contents/generations/tasks")
    @django_db_connection
    def seedance_list(request: Request, caller=Depends(caller_dependency),
            page_num: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=500),
            model: str | None = Query(None, alias="filter.model"),
            service_tier: Literal["default", "flex"] = Query("default", alias="filter.service_tier"),
            status: Literal["queued", "running", "succeeded", "failed", "cancelled", "expired"] | None = Query(None, alias="filter.status"),
            task_ids: list[str] | None = Query(None, alias="filter.task_ids")):
        """按状态、模型或重复的 filter.task_ids 筛选本应用的任务。"""
        from ..service.seedance_service import list_tasks, ark_result
        page = list_tasks(caller, str(request.base_url).rstrip("/"), page_num, page_size,
                          model, service_tier, status, task_ids)
        if request.url.path.startswith("/api/v3/"):
            page["items"] = [ark_result(item) for item in page["items"]]
        return page

    @router.delete("/contents/generations/tasks/{task_id}")
    @django_db_connection
    def seedance_delete(task_id: Annotated[str, Path(min_length=1, max_length=64)], caller=Depends(caller_dependency)):
        """取消尚在本地排队的任务，或删除终态任务的查询记录。"""
        from ..service.seedance_service import delete_task
        return delete_task(caller, task_id)

    # One synchronous DB scope for the high-volume key-authenticated GET.
    # Session requests still use the original application dependency.
    key_poll = caller_dependency is by_key

    @router.get("/contents/generations/tasks/{task_id}")
    @django_db_connection
    def seedance_get(request: Request, task_id: Annotated[str, Path(min_length=1, max_length=64)],
            response: Response, identity=Depends(bearer if key_poll else caller_dependency)):
        from ..service.seedance_service import result, ark_result, retry_after
        caller = _authenticate_key(request, identity) if key_poll else identity
        item = result(caller, task_id, str(request.base_url).rstrip("/"))
        response.headers["Retry-After"] = str(retry_after(item))
        return ark_result(item) if request.url.path.startswith("/api/v3/") else item

    return router


def generation_routes(caller_dependency):
    router = APIRouter(route_class=PlatformRoute)
    router.include_router(seedance_routes(caller_dependency))

    def polling_response(result, response):
        response.headers["Cache-Control"] = "private, no-store"
        if result["status"] in {"queued", "running"}:
            delay = 5 if result["task_type"].endswith("_to_video") else 2
            response.headers["Retry-After"] = str(delay)
        return result

    @router.post("/files", status_code=201, response_model=UploadedFile)
    @django_db_connection
    def upload_file(file: UploadFile = File(...), caller=Depends(caller_dependency)):
        """上传此应用所有的图片、音频或视频，取得用于生成请求的 file_id。"""
        return upload(caller, file)

    @router.get("/files", response_model=ApplicationFileList)
    @django_db_connection
    def list_files(caller=Depends(caller_dependency), limit: int = Query(20, ge=1, le=100),
                   offset: int = Query(0, ge=0, le=2**63 - 1),
                   media_type: Literal["image", "audio", "video"] | None = Query(None, alias="type")):
        """按创建时间倒序列出本应用上传的素材和未归档的成功结果。"""
        from ..service.open_platform_files import list_application_files
        return list_application_files(caller, limit=limit, offset=offset, media_type=media_type)

    @router.get("/files/{file_id}", response_model=UploadedFile)
    @django_db_connection
    def file_info(file_id: Annotated[int, Path(gt=0, le=2**63 - 1)], caller=Depends(caller_dependency)):
        from ..service.open_platform_files import describe_file
        return describe_file(caller, file_id)

    @router.get("/files/{file_id}/download", response_class=StreamingResponse)
    @django_db_connection
    def input_content(file_id: Annotated[int, Path(gt=0, le=2**63 - 1)], caller=Depends(caller_dependency),
                      range_header: Annotated[str | None, Header(alias="Range")] = None):
        """验证应用素材归属后返回原文件，支持音视频 Range 预览。"""
        from ..service.open_platform_files import application_file, stream_file
        return stream_file(application_file(caller, file_id), range_header)

    @router.post("/quotes", response_model=Quote)
    @django_db_connection
    def quote(body: GenerationRequest, caller=Depends(caller_dependency)):
        return service.quote(caller, body)

    @django_db_connection
    def submit(caller, body, idempotency_key):
        return service.create(caller, body, idempotency_key)

    @router.post("/generations", status_code=202, response_model=PublicGeneration)
    async def create_generation(body: GenerationRequest, response: Response, caller=Depends(caller_dependency),
                                idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128,
                                    pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")] = None):
        # Do not queue again behind other paid submissions just to validate
        # a committed 202 receipt. Keep all ORM work in the synchronous scope.
        result = await run_in_threadpool(submit, caller, body, idempotency_key)
        return polling_response(result, response)

    @router.get("/generations", response_model=GenerationList)
    @django_db_connection
    def list_generations(caller=Depends(caller_dependency), limit: int = Query(20, ge=1, le=100),
                         offset: int = Query(0, ge=0), model: PublicId | None = None, status: PublicStatus | None = None,
                         source: Literal["api", "playground"] | None = None,
                         task_id: Annotated[str | None, Query(max_length=64, pattern=r"^[A-Za-z0-9._:-]*$")] = None,
                         archived: bool | None = None):
        return service.history(caller, limit=limit, offset=offset, model_id=model, status=status,
                               source=source, task_id=task_id, archived=archived)

    key_poll = caller_dependency is by_key

    @django_db_connection
    def read_generation(request, identity, task_id):
        caller = _authenticate_key(request, identity) if key_poll else identity
        return service.get(caller, task_id)

    @router.get("/generations/{task_id}", response_model=PublicGeneration)
    async def get_generation(request: Request, task_id: Annotated[str, Path(min_length=1, max_length=64)],
                             response: Response, identity=Depends(_poll_credentials if key_poll else caller_dependency)):
        result = await run_in_threadpool(read_generation, request, identity, task_id)
        return polling_response(result, response)

    @router.get("/generations/{task_id}/outputs/{file_id}", response_class=StreamingResponse,
                responses={200: {"content": {kind: {"schema": {"type": "string", "format": "binary"}}
                                              for kind in ("image/*", "audio/*", "video/*", "application/octet-stream")}},
                           206: {"description": "返回音频或视频的一个字节范围"},
                           416: {"description": "范围无效，Content-Range 含文件总大小"}})
    @django_db_connection
    def download(task_id: Annotated[str, Path(min_length=1, max_length=64)], file_id: Annotated[int, Path(gt=0)],
                 caller=Depends(caller_dependency), range_header: Annotated[str | None, Header(alias="Range")] = None):
        """验证应用和文件归属后，流式返回媒体；图片最大 20 MiB，音视频最大 256 MiB。"""
        return service.download(caller, task_id, file_id, range_header)

    @router.get("/usage", response_model=Usage)
    @django_db_connection
    def usage(caller=Depends(caller_dependency), days: int = Query(30, ge=1, le=90),
              timezone: Literal["UTC", "Asia/Shanghai"] = "Asia/Shanghai"):
        return service.usage(caller, days=days, report_timezone=timezone)

    return router


v1_router = APIRouter(prefix="/api/open/v1", route_class=PlatformRoute, tags=["HiSpeed Open API"])
v1_router.include_router(generation_routes(by_key))
from .openai_image_controller import routes as openai_image_routes
v1_router.include_router(openai_image_routes(by_key,PlatformRoute))
from .open_chat_controller import routes as open_chat_routes
v1_router.include_router(open_chat_routes(by_key))


@django_db_connection
def _model_list(caller):
    from ..service.openai_image_service import discovery
    result = service.caller_models(caller)
    from ..service.openai_image_service import model_summary
    from ..service.open_chat_service import supported
    data = discovery(result['items'])
    data.extend(model_summary(item) for item in result['items'] if supported(item))
    return OpenAIModelList.model_validate({**result, 'data': data}).model_dump_json(by_alias=True)


# Share only work waiting for a thread. Remove the entry BEFORE reading
# publication state so no later request can reuse an old policy or response.
_waiting_catalogs = {}
_catalog_lock = Lock()


async def _queued_catalog(caller):
    key = (asyncio.get_running_loop(), caller.user_id, caller.app_id, caller.key_id, caller.family_id,
           caller.scope.model_dump_json() if caller.scope else None)

    def read():
        with _catalog_lock:
            if _waiting_catalogs.get(key) is task:
                del _waiting_catalogs[key]
        return _model_list(caller)

    def cleanup(done):
        # The worker may never start during shutdown or thread-pool failure.
        with _catalog_lock:
            if _waiting_catalogs.get(key) is done:
                del _waiting_catalogs[key]
        if not done.cancelled():
            done.exception()  # The last waiting client may have disconnected.

    with _catalog_lock:
        task = _waiting_catalogs.get(key)
        if task is None:
            task = asyncio.create_task(run_in_threadpool(read))
            _waiting_catalogs[key] = task
            task.add_done_callback(cleanup)
    return await asyncio.shield(task)


@v1_router.get("/models", response_model=OpenAIModelList)
async def public_models(caller=Depends(by_key)):
    # Authentication and quota consumption always run for each caller.
    return Response(content=await _queued_catalog(caller), media_type="application/json")


@v1_router.get("/models/{model_id}", response_model=PublicOpenAIModel)
@django_db_connection
def public_model(model_id: PublicId, caller=Depends(by_key)):
    from ..service.openai_image_service import model_summary
    model = service.caller_model(caller, model_id)
    return {**model, **model_summary(model)}


@v1_router.get("/openapi.json", include_in_schema=False)
def public_openapi():
    from .open_upload_controller import router as upload_router
    return get_openapi(title="HiSpeed Open API", version="1.0.0", routes=[*v1_router.routes, *upload_router.routes])


public_router = APIRouter()
public_router.include_router(v1_router)
public_router.include_router(seedance_routes(by_key), prefix="/api/v3", tags=["Seedance 2.5"])


developer_router = APIRouter(prefix="/api/developers", route_class=PlatformRoute, tags=["Developer Console"], dependencies=[Depends(by_session)])
developer_router.include_router(generation_routes(by_app), prefix="/applications/{app_id}")


@developer_router.post("/applications/{app_id}/generations/{task_id}/archive", response_model=PublicGeneration)
@django_db_connection
def archive_generation(task_id: Annotated[str, Path(min_length=1, max_length=64)],
                       body: GenerationArchive, caller=Depends(by_app)):
    """Reversible console visibility only; retains files, accounting and idempotency."""
    return service.archive(caller, task_id, body.archived)


@developer_router.get("/models", response_model=PublicModelList)
@django_db_connection
def console_models(user_id=Depends(by_session)):
    return service.models(user_id)


@developer_router.get("/applications")
@django_db_connection
def applications(user_id=Depends(by_session)):
    return service.applications(user_id)


@developer_router.get('/generations/{task_id}/context')
@django_db_connection
def generation_context(task_id: Annotated[str, Path(min_length=1, max_length=64)], user_id=Depends(by_session)):
    return service.generation_context(user_id, task_id)


@developer_router.post("/applications", status_code=201)
@django_db_connection
def create_application(body: NamedResource, user_id=Depends(by_session)):
    return service.create_application(user_id, body.name)


@developer_router.get("/applications/{app_id}/keys")
@django_db_connection
def keys(caller=Depends(by_app)):
    return service.keys(caller)


@developer_router.post("/applications/{app_id}/keys", status_code=201)
@django_db_connection
def issue_key(body: KeyCreate, caller=Depends(by_app)):
    return service.issue_key(caller, body.name, body.spend_limit_cny)


@developer_router.patch('/applications/{app_id}/keys/{key_id}')
@django_db_connection
def edit_key(key_id: UUID, body: KeyEdit, caller=Depends(by_app)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise service.OpenError(422, 'invalid_request', '请选择要修改的密钥名称或消费上限')
    return service.edit_key(caller, key_id, changes)


@developer_router.post("/applications/{app_id}/keys/{key_id}/rotate", status_code=201)
@django_db_connection
def rotate(key_id: UUID, caller=Depends(by_app)):
    return service.change_key(caller, key_id, rotate=True)


@developer_router.post("/applications/{app_id}/keys/{key_id}/revoke")
@django_db_connection
def revoke(key_id: UUID, caller=Depends(by_app)):
    return service.change_key(caller, key_id, rotate=False)


@developer_router.get("/applications/{app_id}/webhook")
@django_db_connection
def webhook_configuration(caller=Depends(by_app)):
    return webhooks.configuration(caller)


@developer_router.put("/applications/{app_id}/webhook")
@django_db_connection
def set_webhook(body: WebhookSettings, caller=Depends(by_app)):
    return webhooks.configure(caller, url=body.url, enabled=body.enabled)


@developer_router.post("/applications/{app_id}/webhook/rotate")
@django_db_connection
def rotate_webhook_key(caller=Depends(by_app)):
    return webhooks.configure(caller, rotate=True)


@developer_router.get("/applications/{app_id}/webhook/deliveries")
@django_db_connection
def webhook_deliveries(caller=Depends(by_app), limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return webhooks.deliveries(caller, limit, offset)


@developer_router.post("/applications/{app_id}/webhook/deliveries/{event_id}/retry")
@django_db_connection
def retry_webhook(event_id: UUID, caller=Depends(by_app)):
    return webhooks.retry(caller, event_id)


@developer_router.get('/entitlement')
@django_db_connection
def console_entitlement(user_id=Depends(by_session)):
    from ..service.open_platform_operations import entitlement
    return entitlement(user_id)
