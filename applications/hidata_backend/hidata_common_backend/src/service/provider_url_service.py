"""Resolve storage addresses after callers have checked access to a file."""

from urllib.parse import urlsplit

from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.service.files_service import (
    FileService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def provider_url(record: File) -> str:
    """Sign private sources and restrict other URLs to the configured OSS host."""
    from .open_local_storage import is_local, provider_url as signed_local_url
    if is_local(record):
        return signed_local_url(record)
    if FileService.private_oss(record) or (record.metadata or {}).get("source") in ("open_platform", "showcase_remix"):
        return FileService.build_access_url(record)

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
    ):
        raise BusinessException(message="文件访问地址不可用", status_code=404)

    return candidate
