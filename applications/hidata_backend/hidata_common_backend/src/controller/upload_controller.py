from fastapi import (
    APIRouter,
    Depends,
    File as FastAPIFile,
    Form,
    Header,
    Path,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse, RedirectResponse, Response
from ..service import open_local_storage

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
    FileMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.service.files_service import (
    FileService,
)
from applications.hidata_backend.hidata_common_backend.src.service.media_content_service import (
    stream_image_content,
    stream_media_content,
)
from applications.hidata_backend.hidata_common_backend.src.service.media_delivery_service import (
    media_reader,
    owned_media_by_url,
    thumbnail_response,
)
from applications.hidata_backend.hidata_common_backend.src.service.provider_url_service import (
    provider_url as _provider_url,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

upload_router = APIRouter(
    prefix="/api/upload",
    tags=["hidata_common_backend模块"],
)


def _owned_file(user_id: int, file_id: int) -> File:
    record = FileMapper.get_user_file_by_id(user_id=user_id, file_id=file_id)
    if record is None:
        raise BusinessException(message="文件不存在或无权访问", status_code=404)
    return record


def _client_content_url(file_id: int) -> str:
    return f"/api/upload/content/{file_id}"


@upload_router.post(
    "/reference",
    response_model=ResponseApi[dict],
)
@django_db_connection
def upload_reference(
    file: UploadFile = FastAPIFile(...),
    task_type: str = Form(default="reference_upload"),
    prompt: str | None = Form(default=None),
    canvas_id: str | None = Form(default=None),
    node_id: str | None = Form(default=None),
    node_type: str | None = Form(default=None),
    upload_recovery_id: str | None = Form(default=None, max_length=128),
    user_id: int = Depends(get_current_user_id),
):
    uploaded = FileService.upload_file(
        user_id=user_id,
        upload_file=file,
        extra_metadata={
            "source": "upload",
            "module": "hidata_common_backend",
            "generation_mode": task_type,
            "prompt": prompt,
            "canvas_id": canvas_id,
            "node_id": node_id,
            "node_type": node_type,
            **({"upload_recovery_id": upload_recovery_id} if isinstance(upload_recovery_id, str) and upload_recovery_id else {}),
        },
    )
    record = _owned_file(user_id, uploaded.id)
    return success_response(
        data={
            "url": _client_content_url(record.id),
            "key": record.storage_path,
            "media_type": record.file_type or "file",
            "content_type": record.mime_type,
            "filename": record.original_name or record.file_name,
            "size": record.file_size,
            "file_id": record.id,
            "task": {
                "id": record.id,
                "status": "succeeded",
                "task_type": task_type,
            },
        },
        message="文件上传成功",
    )


@upload_router.get("/model-content/{file_id}")
@django_db_connection
def authenticated_model_content(
    file_id: int = Path(..., ge=1),
    user_id: int = Depends(get_current_user_id),
):
    # Resolve only an owned DB record; never proxy an arbitrary client URL.
    record = _owned_file(user_id, file_id)
    if record.file_type != "model" or record.mime_type != "model/gltf-binary":
        raise BusinessException(message="三维模型不存在", status_code=404)
    if open_local_storage.is_local(record):
        return _private_file(record)
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.utils.glb_validation import MAX_GLB_BYTES, read_model_bytes
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil
    import alibabacloud_oss_v2 as oss

    if not record.file_size or not 0 < record.file_size <= MAX_GLB_BYTES:
        raise BusinessException(message="模型大小不可用", status_code=422)
    result = oss_client.get_object(oss.models.GetObjectRequest(
        bucket=settings.ALIYUN_OSS_BUCKET,
        key=OssUtil._validate_object_key(record.storage_path),
    ))
    try:
        content = read_model_bytes(result.body, record.file_size)
    except ValueError as exc:
        raise BusinessException(message="模型内容不完整，请重新上传", status_code=502) from exc
    return Response(content, media_type="model/gltf-binary", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@upload_router.get("/image-content")
@django_db_connection
def authenticated_image_content(
    url: str = Query(min_length=1, max_length=4096),
    user_id: int = Depends(get_current_user_id),
):
    record = owned_media_by_url(user_id, url)
    return stream_image_content(record, media_reader(record))


@upload_router.get("/media-content")
@django_db_connection
def authenticated_media_content(
    url: str = Query(min_length=1, max_length=4096),
    user_id: int = Depends(get_current_user_id),
):
    record = owned_media_by_url(user_id, url)
    # Downloads fall back to this same-origin stream when direct OSS fetch
    # is unavailable. Keep the original, including for transcoded videos.
    stream = stream_image_content if record.file_type == "image" else stream_media_content
    return stream(record, media_reader(record))


@upload_router.get("/download-url", response_model=ResponseApi[dict])
@django_db_connection
def direct_download_url(
    url: str = Query(min_length=1, max_length=4096),
    user_id: int = Depends(get_current_user_id),
):
    record = owned_media_by_url(user_id, url)
    direct = _provider_url(record) if record.storage_type == "oss" else None
    return success_response(data={"url": direct, "delivery": "cdn" if direct else "proxy"})


@upload_router.get("/thumbnail")
@django_db_connection
def media_thumbnail(
    url: str = Query(min_length=1, max_length=4096),
    variant: str = Query(default="default", pattern="^(default|canvas)$"),
    user_id: int = Depends(get_current_user_id),
):
    return thumbnail_response(owned_media_by_url(user_id, url), variant)


def _private_file(record):
    from ..service.media_content_service import IMAGE_MIME_TYPES, PUBLIC_MEDIA_TYPES
    supported = {"image": IMAGE_MIME_TYPES, **PUBLIC_MEDIA_TYPES, "model": {"model/gltf-binary"},
                 "document": {"text/plain", "application/pdf"}}
    if record.mime_type not in supported.get(record.file_type, ()):
        raise BusinessException("素材格式不可用", 422)
    return FileResponse(open_local_storage.owned_path(record), media_type=record.mime_type, headers={
        "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "attachment" if record.file_type == "document" else "inline",
    })


@upload_router.api_route("/provider-input/{file_id}", methods=["GET", "HEAD"], include_in_schema=False)
@django_db_connection
def provider_input(file_id: int = Path(..., ge=1, lt=2**63), ticket: str = Query(..., alias="sig", max_length=256)):
    owner = open_local_storage.provider_owner(file_id, ticket)
    record = _owned_file(owner, file_id)
    if record.file_type not in {"image", "video", "audio"}:
        raise BusinessException("素材不可用", 404)
    return _private_file(record)


@upload_router.api_route("/content/{file_id}", methods=["GET", "HEAD"])
@django_db_connection
def authenticated_file_content(
    file_id: int = Path(..., ge=1),
    user_id: int = Depends(get_current_user_id),
    range_header: str | None = Header(default=None, alias="Range"),
    thumbnail: bool = False,
    variant: str = Query(default="default", pattern="^(default|canvas)$"),
):
    record = _owned_file(user_id, file_id)
    if thumbnail:
        return thumbnail_response(record, variant)
    if open_local_storage.is_local(record) and (record.metadata or {}).get("app_local"):
        return _private_file(record)
    if getattr(record, "storage_type", None) == "local" and (getattr(record, "metadata", None) or {}).get("hispeed_local"):
        from ..service.open_local_storage import open_object
        from ..service.media_content_service import stream_open_audio_video
        if record.file_type == "image":
            return stream_image_content(record, open_object)
        return stream_open_audio_video(record, open_object, range_header)
    from ..service.video_preview_jobs import browser_media
    record = browser_media(record)
    return RedirectResponse(
        url=_provider_url(record),
        status_code=307,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Media-Delivery": "direct-oss",
        },
    )


@upload_router.get(
    "/assets",
    response_model=ResponseApi[dict],
)
@django_db_connection
def list_assets(
    kind: str = Query(default="all", pattern="^(all|image|video|audio|document|model)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=60, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    file_type = None if kind == "all" else kind
    result = FileService.list_user_files(
        user_id=user_id,
        file_type=file_type,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    records = [
        {
            "id": item.id,
            "kind": item.file_type or "file",
            "name": item.original_name or item.file_name,
            "url": _client_content_url(item.id),
            "created_at": item.created_at,
            "source": (
                "generated"
                if (item.metadata or {}).get("source")
                not in {None, "", "upload", "user_upload"}
                else "upload"
            ),
        }
        for item in result.items
    ]
    return success_response(
        data={
            "records": records,
            "total": result.total,
            "page": page,
            "page_size": page_size,
        },
        message="获取资产成功",
    )
