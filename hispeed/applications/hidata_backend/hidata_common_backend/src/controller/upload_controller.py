from urllib.parse import urlsplit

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
from fastapi.responses import RedirectResponse, Response

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import matches_object_path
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


def _provider_url(record: File) -> str:
    if (record.metadata or {}).get("source") == "open_platform":
        return FileService.build_access_url(record)
    if (record.metadata or {}).get("source") == "showcase_remix":
        from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
            ShowcaseStorage,
        )

        return ShowcaseStorage.build_access_url(record.storage_path)
    configured_domain = (settings.ALIYUN_OSS_DOMAIN or "").strip().rstrip("/")
    candidate = (record.public_url or "").strip()
    if not candidate and configured_domain:
        candidate = f"{configured_domain}/{record.storage_path.lstrip('/')}"

    try:
        configured = urlsplit(configured_domain)
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise BusinessException(message="文件访问地址不可用", status_code=404) from exc

    allowed_schemes = {"https"}
    if (settings.APP_ENV or "").strip().lower() in {"development", "test"}:
        allowed_schemes.add("http")

    if (
        not candidate
        or parsed.scheme not in allowed_schemes
        or not parsed.hostname
        or not configured.hostname
        or parsed.hostname != configured.hostname
        or not matches_object_path(parsed.path, record.storage_path)
    ):
        raise BusinessException(message="文件访问地址不可用", status_code=404)

    return candidate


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


@upload_router.get("/media-content")
@django_db_connection
def authenticated_media_content(
    url: str = Query(min_length=1, max_length=4096),
    user_id: int = Depends(get_current_user_id),
):
    # The recorded production architecture already serves this route. In the
    # modular backend resolve only a registered file ID, not arbitrary URLs.
    file_id = FileService.extract_client_file_id(url)
    if not file_id:
        raise BusinessException(message="请使用已保存的音视频素材", status_code=422)
    record = _owned_file(user_id, file_id)
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.service.media_content_service import stream_media_content
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil
    import alibabacloud_oss_v2 as oss

    def open_object(key):
        return oss_client.get_object(oss.models.GetObjectRequest(
            bucket=settings.ALIYUN_OSS_BUCKET,
            key=OssUtil._validate_object_key(key),
        )).body

    return stream_media_content(record, open_object)


@upload_router.get("/content/{file_id}")
@django_db_connection
def authenticated_file_content(
    file_id: int = Path(..., ge=1),
    user_id: int = Depends(get_current_user_id),
    range_header: str | None = Header(default=None, alias="Range"),
):
    record = _owned_file(user_id, file_id)
    if getattr(record, "storage_type", None) == "local" and (getattr(record, "metadata", None) or {}).get("hispeed_local"):
        from ..service.open_local_storage import open_object
        from ..service.media_content_service import stream_image_content, stream_open_audio_video
        if record.file_type == "image":
            return stream_image_content(record, open_object)
        return stream_open_audio_video(record, open_object, range_header)
    from applications.hidata_backend.hidata_common_backend.src.service.video_playback_service import playback_record
    record = playback_record(record)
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
