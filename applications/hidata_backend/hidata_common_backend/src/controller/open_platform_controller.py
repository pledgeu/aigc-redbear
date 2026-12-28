import logging
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, Path, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..config.django_config import django_db_connection
from ..schema.open_platform_schema import (
    GenerationList, GenerationRequest, NamedResource, KeyCreate, KeyEdit, PublicGeneration, PublicId,
    PublicModel, PublicModelList, OpenAIModelList, PublicOpenAIModel, PublicStatus, Quote, UploadedFile, Usage, WebhookSettings, GenerationArchive,
)
from ..service import open_platform_service as service
from ..service import open_webhook_service as webhooks
from ..service.open_platform_files import upload
from ..service.open_platform_timing import REQUEST_STARTED_AT
from ..utils.exception import BusinessException
from ..utils.jwt_util import get_current_user_id
from ..utils.logging_config import current_request_id

logger = logging.getLogger("hidata.common.open_platform")


class PlatformRoute(APIRoute):
    """Keep the public error shape stable, including FastAPI dependency validation."""

    def validation_error(self, exc):
        return service.OpenError(422, "invalid_request", "字段缺失或格式无效，请检查请求结构")

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            retry_after = 60
            try:
                response = await handler(request)
                response.headers["Cache-Control"] = "private, no-store"
                return response
            except service.OpenError as exc:
                error = exc
            except RequestValidationError as exc:
                # A validation exception can contain an entire submitted value.
                error = self.validation_error(exc)
            except (HTTPException, BusinessException) as exc:
                status = exc.status_code
                retry_after = getattr(exc, "retry_after", 60)
                reasons = {
                    400: ("invalid_request", "请求参数不符合模型要求"),
                    401: ("unauthenticated", "身份验证失败"),
                    402: ("insufficient_points", "账户积分不足"),
                    403: ("forbidden", "当前账号没有操作权限"),
                    404: ("not_found", "资源不存在或当前账号无法访问"),
                    409: ("conflict", "请求与当前状态冲突"),
                    413: ("storage_limit", "存储空间或文件大小超出限制"),
                    415: ("unsupported_media_type", "文件格式不受支持或文件内容不符合类型"),
                    422: ("invalid_request", "输入参数不符合模型要求"),
                    429: ("rate_limited", "请求已达到额度限制，请稍后重试"),
                }
                code, message = reasons.get(status, ("service_unavailable", "服务暂不可用"))
                error = service.OpenError(422 if status == 400 else status, code, message, retryable=status >= 500 or status == 429)
            except Exception as exc:
                # Diagnostics must not include raw request bodies, headers, secrets or SQL parameters.
                logger.error("open_platform_request_failed", extra={"exception_type": type(exc).__name__})
                error = service.OpenError(500, "internal_error", "服务暂不可用，请凭请求号联系支持", retryable=True)
            headers = {"Cache-Control": "private, no-store"}
            if error.status == 401 and request.url.path.startswith("/api/open/v1/"):
                headers["WWW-Authenticate"] = "Bearer"
            if error.status == 429:
                headers["Retry-After"] = str(retry_after)
            return JSONResponse(status_code=error.status, headers=headers, content={"error": {
                "code": error.code, "message": error.message, "retryable": error.retryable,
                "request_id": current_request_id(),
                **({"details": error.details} if error.details is not None else {}),
            }})

        async def timed_handle(request: Request):
            token = REQUEST_STARTED_AT.set(datetime.now(timezone.utc))
            try:
                return await handle(request)
            finally:
                REQUEST_STARTED_AT.reset(token)

        return timed_handle


bearer = HTTPBearer(auto_error=False, scheme_name="ApiKey", description="来自 HiSpeed 应用控制台的 API Key")


@django_db_connection
def by_key(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    return service.authenticate(credentials.credentials if credentials else "")


@django_db_connection
def by_session(user_id: int = Depends(get_current_user_id)):
    service.GenerateService._validate_active_user(user_id)
    from ..service.open_console_access import require_console_access
    require_console_access(user_id)
    return user_id


@django_db_connection
def by_app(app_id: UUID, user_id: int = Depends(get_current_user_id)):
    return service.owned_app(user_id, app_id)


def generation_routes(caller_dependency):
    router = APIRouter(route_class=PlatformRoute)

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

    @router.post("/quotes", response_model=Quote)
    @django_db_connection
    def quote(body: GenerationRequest, caller=Depends(caller_dependency)):
        return service.quote(caller, body)

    @router.post("/generations", status_code=202, response_model=PublicGeneration)
    @django_db_connection
    def create_generation(body: GenerationRequest, response: Response, caller=Depends(caller_dependency),
                          idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128,
                              pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")] = None):
        return polling_response(service.create(caller, body, idempotency_key), response)

    @router.get("/generations", response_model=GenerationList)
    @django_db_connection
    def list_generations(caller=Depends(caller_dependency), limit: int = Query(20, ge=1, le=100),
                         offset: int = Query(0, ge=0), model: PublicId | None = None, status: PublicStatus | None = None,
                         source: Literal["api", "playground"] | None = None,
                         task_id: Annotated[str | None, Query(max_length=64, pattern=r"^[A-Za-z0-9._:-]*$")] = None,
                         archived: bool | None = None):
        return service.history(caller, limit=limit, offset=offset, model_id=model, status=status,
                               source=source, task_id=task_id, archived=archived)

    @router.get("/generations/{task_id}", response_model=PublicGeneration)
    @django_db_connection
    def get_generation(task_id: Annotated[str, Path(min_length=1, max_length=64)], response: Response, caller=Depends(caller_dependency)):
        return polling_response(service.get(caller, task_id), response)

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


public_router = APIRouter(prefix="/api/open/v1", route_class=PlatformRoute, tags=["HiSpeed Open API"])
public_router.include_router(generation_routes(by_key))
from .openai_image_controller import routes as openai_image_routes
public_router.include_router(openai_image_routes(by_key,PlatformRoute))
from .open_chat_controller import routes as open_chat_routes
public_router.include_router(open_chat_routes(by_key, PlatformRoute))


@public_router.get("/models", response_model=OpenAIModelList)
@django_db_connection
def public_models(caller=Depends(by_key)):
    from ..service.openai_image_service import discovery
    result = service.models(caller.user_id)
    from ..service.openai_image_service import model_summary
    from ..service.open_chat_service import supported
    data = discovery(result['items'])
    data.extend(model_summary(item) for item in result['items'] if supported(item))
    return {**result, 'data': data}


@public_router.get("/models/{model_id}", response_model=PublicOpenAIModel)
@django_db_connection
def public_model(model_id: PublicId, caller=Depends(by_key)):
    from ..service.openai_image_service import model_summary
    model = service.model(caller.user_id, model_id)
    return {**model, **model_summary(model)}


@public_router.get("/openapi.json", include_in_schema=False)
def public_openapi():
    from .open_upload_controller import router as upload_router
    return get_openapi(title="HiSpeed Open API", version="1.0.0", routes=[*public_router.routes, *upload_router.routes])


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
