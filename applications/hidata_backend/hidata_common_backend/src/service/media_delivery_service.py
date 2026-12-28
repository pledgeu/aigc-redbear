"""Resolve browser media requests from owned file rows, never remote input URLs."""
from datetime import timedelta
from io import BytesIO
from urllib.parse import urlsplit

import alibabacloud_oss_v2 as oss
from fastapi.responses import RedirectResponse, Response

from ..config.oss_client import model_input_signer, oss_client
from ..config.settings import settings
from ..mapper.files_mapper import FileMapper
from ..model.files_model import File
from ..utils.exception import BusinessException
from ..utils.oss_util import OssUtil
from .files_service import FileService
from .media_content_service import IMAGE_MIME_TYPES, MAX_OPEN_IMAGE_BYTES


def owned_media_by_url(user_id: int, url: str) -> File:
    try:
        parsed = urlsplit(url)
        file_id = FileService.extract_client_file_id(url)
        if file_id and file_id <= 2**63 - 1:
            record = FileMapper.get_user_file_by_id(user_id=user_id, file_id=file_id)
        else:
            # Older Canvas snapshots used full OSS addresses including expired
            # signatures. Discard the query. Never forward the supplied URL.
            key = OssUtil.extract_managed_object_key(url) if parsed.scheme == "https" else None
            if not key:
                raise BusinessException("请使用已保存的素材", status_code=422)
            record = File.objects.filter(user_id=user_id, status=1, storage_path=key).first()
    except (RuntimeError, ValueError) as exc:
        raise BusinessException("素材地址无效", status_code=422) from exc
    if record is None or record.file_type not in {"image", "video", "audio"}:
        raise BusinessException("文件不存在或无权访问", status_code=404)
    return record


def _tenant_key(record: File) -> str:
    key = FileService.tenant_oss_key(record)
    if not key:
        raise BusinessException("素材地址不可用", status_code=404)
    return key


def media_reader(record: File):
    from .open_local_storage import is_local, open_object
    if is_local(record):
        if not record.storage_path.startswith(f"hidata_ai/users/{record.user_id}/"):
            raise BusinessException("素材地址不可用", status_code=404)
        return open_object

    def read(_key):
        return oss_client.get_object(oss.models.GetObjectRequest(
            bucket=settings.ALIYUN_OSS_BUCKET, key=_tenant_key(record),
        )).body

    return read


def _local_thumbnail(record: File, size: int) -> Response:
    # Local development storage has no OSS image processor. Cap decoding as
    # well as source bytes and only read a still image's first frame.
    from PIL import Image, ImageOps

    if record.mime_type not in IMAGE_MIME_TYPES or not 0 < (record.file_size or 0) <= MAX_OPEN_IMAGE_BYTES:
        raise BusinessException("不支持该素材的缩略图", status_code=422)
    body = media_reader(record)(record.storage_path)
    source = BytesIO()
    try:
        for chunk in body.iter_bytes():
            if source.tell() + len(chunk) > record.file_size:
                raise BusinessException("图片大小与记录不符", status_code=502)
            source.write(chunk)
    finally:
        body.close()
    if source.tell() != record.file_size:
        raise BusinessException("图片内容不完整", status_code=502)
    output = BytesIO()
    try:
        with Image.open(source) as image:
            if image.width * image.height > 24_000_000:
                raise BusinessException("图片尺寸过大", status_code=413)
            image.thumbnail((size, size))
            ImageOps.exif_transpose(image).save(output, format="WEBP", quality=68)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise BusinessException("无法读取缩略图", status_code=422) from exc
    return Response(output.getvalue(), media_type="image/webp", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


def _local_video_thumbnail(record: File, size: int) -> Response:
    import subprocess
    from .open_local_storage import owned_path

    path = owned_path(record)
    container = "matroska" if record.mime_type == "video/webm" else "mov"
    try:
        image = subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-protocol_whitelist", "file",
            "-f", container, "-i", str(path), "-frames:v", "1",
            "-vf", f"scale={size}:{size}:force_original_aspect_ratio=decrease",
            "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1",
        ], capture_output=True, timeout=8, check=True).stdout
        if not image:
            raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError):
        raise BusinessException("无法读取视频缩略图", 422) from None
    return Response(image, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


def thumbnail_response(record: File, variant: str):
    size = 480 if variant == "canvas" else 720
    if record.file_type == "image":
        if record.storage_type == "local":
            return _local_thumbnail(record, size)
        process = f"image/resize,m_lfit,w_{size},h_{size}/quality,q_68/format,webp"
    elif record.file_type == "video":
        if record.storage_type == "local" and (record.metadata or {}).get("app_local"):
            return _local_video_thumbnail(record, size)
        process = f"video/snapshot,t_1000,f_jpg,w_{size},h_{size},m_fast"
    else:
        raise BusinessException("请选择图片或视频素材", status_code=422)
    # Sign the transformation with the original tenant key. Appending a query
    # to a pre-signed URL would invalidate it for private objects.
    signed = model_input_signer().presign(
        oss.models.GetObjectRequest(
            bucket=settings.ALIYUN_OSS_BUCKET, key=_tenant_key(record), process=process,
        ),
        expires=timedelta(minutes=10),
    )
    return RedirectResponse(signed.url, status_code=307, headers={
        "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
    })
