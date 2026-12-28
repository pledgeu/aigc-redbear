"""Bounded streaming of owned media objects."""
import re

from starlette.background import BackgroundTask
from starlette.responses import Response, StreamingResponse

from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

MAX_MEDIA_READ_BYTES = 256 * 1024 * 1024
MAX_OPEN_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/avif"}
PUBLIC_MEDIA_TYPES = {
    "audio": {"audio/mpeg", "audio/mp3", "audio/mp4", "audio/x-m4a", "audio/wav", "audio/x-wav",
              "audio/ogg", "audio/opus", "audio/aac", "audio/flac", "audio/webm", "audio/pcm"},
    "video": {"video/mp4", "video/webm", "video/quicktime", "video/x-m4v"},
}


def stream_media_content(record, open_object):
    # Ownership is checked by the caller before any storage request. The object
    # key comes from that owned row, never from a URL supplied by the browser.
    if record.file_type not in {"audio", "video"}:
        raise BusinessException(message="请选择音频或视频素材", status_code=422)
    if not record.file_size or not 0 < record.file_size <= MAX_MEDIA_READ_BYTES:
        raise BusinessException(message="素材为空或超过 256 MB", status_code=413)
    return _stream_content(record, open_object, record.mime_type)


def stream_image_content(record, open_object):
    if record.file_type != "image" or record.mime_type not in IMAGE_MIME_TYPES:
        raise BusinessException(message="结果图片格式暂不支持", status_code=422)
    if not record.file_size or not 0 < record.file_size <= MAX_OPEN_IMAGE_BYTES:
        raise BusinessException(message="图片为空或超过 20 MB", status_code=413)
    response = _stream_content(record, open_object, record.mime_type)
    response.headers["Content-Disposition"] = "inline"
    return response


def _byte_range(value, total):
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value)
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()
    if not first:
        length = min(int(last), total)
        return (total - length, total - 1) if length else None
    start = int(first)
    end = min(int(last), total - 1) if last else total - 1
    return (start, end) if start <= end else None


def stream_open_audio_video(record, open_object, range_header=None):
    raw_pcm = record.file_type == "audio" and record.file_ext == ".pcm" and record.mime_type == "application/octet-stream"
    if not raw_pcm and record.mime_type not in PUBLIC_MEDIA_TYPES.get(record.file_type, ()):
        raise BusinessException(message="结果媒体格式暂不支持", status_code=422)
    if not record.file_size or not 0 < record.file_size <= MAX_MEDIA_READ_BYTES:
        raise BusinessException(message="素材为空或超过 256 MB", status_code=413)
    if range_header is None:
        response = _stream_content(record, open_object, record.mime_type)
    else:
        span = _byte_range(range_header.strip(), record.file_size)
        if span is None:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{record.file_size}",
                                                      "Accept-Ranges": "bytes", "Cache-Control": "private, no-store"})
        response = _stream_content(record, open_object, record.mime_type, span)
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["Content-Disposition"] = "attachment" if raw_pcm else "inline"
    return response


def _stream_content(record, open_object, media_type, span=None):
    expected = record.file_size
    range_headers = {}
    if span is None:
        body = open_object(record.storage_path)
    else:
        start, end = span
        expected = end - start + 1
        body = open_object(record.storage_path, f"bytes={start}-{end}")
        range_headers["Content-Range"] = f"bytes {start}-{end}/{record.file_size}"

    def chunks():
        size = 0
        try:
            for chunk in body.iter_bytes():
                size += len(chunk)
                if size > expected:
                    raise ValueError("媒体文件大小与记录不符")
                yield chunk
            if size != expected:
                raise ValueError("媒体文件内容不完整")
        finally:
            body.close()

    return StreamingResponse(
        chunks(), media_type=media_type, status_code=206 if span else 200,
        headers={
            **range_headers,
            "Content-Length": str(expected),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
        background=BackgroundTask(body.close),
    )
