"""Private media volume. Only the API and worker mount this directory."""
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4
import base64
import os
import re
import time
from urllib.parse import urljoin

import httpx
from applications.shared.public_dns import public_addresses
from ..utils.exception import BusinessException


def app_enabled():
    return bool(os.getenv("APP_MEDIA_STORAGE_DIR"))


def _root():
    if app_enabled():
        root = Path(os.environ["APP_MEDIA_STORAGE_DIR"])
        if not root.is_absolute() or root.resolve() == Path("/"):
            raise ValueError("Invalid private storage directory")
        return root.resolve()
    if os.getenv("APP_ENV") == "development" and os.getenv("HISPEED_LOCAL_STORAGE_DIR"):
        return Path(os.environ["HISPEED_LOCAL_STORAGE_DIR"]).resolve()
    raise ValueError("Private media directory not configured")


def is_local(record):
    meta = getattr(record, "metadata", None) or {}
    return getattr(record, "storage_type", None) == "local" and bool(
        meta.get("app_local") or meta.get("hispeed_local")
    )


def owned_path(record):
    key = record.storage_path
    if not is_local(record) or not key.startswith(f"hidata_ai/users/{record.user_id}/"):
        raise BusinessException("素材不存在或无权访问", 404)
    try:
        path = _path(key)
        if not path.is_file() or path.stat().st_size != record.file_size:
            raise ValueError
        return path
    except (ValueError, OSError):
        raise BusinessException("素材不可用", 404) from None


def video_duration(record):
    """Probe an owned clip only when its saved metadata lacks a usable duration."""
    import math
    import subprocess

    path = owned_path(record)
    container = "matroska" if record.mime_type == "video/webm" else "mov"
    try:
        value = subprocess.run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", container,
            "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path),
        ], capture_output=True, check=True, timeout=5).stdout
        duration = float(value)
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    return round(duration, 3) if math.isfinite(duration) and duration > 0 else None


def _signer():
    from django.core.signing import TimestampSigner
    key = os.getenv("APP_MEDIA_SIGNING_KEY", "")
    if not app_enabled() or len(key.encode()) < 32:
        raise BusinessException("请配置私有素材签名密钥", 503)
    return TimestampSigner(key=key, salt="app.media.provider-input.v1", fallback_keys=[])


def provider_url(record):
    """Issue a bearer ticket only for an already authorized active input."""
    from urllib.parse import urlencode
    origin = os.getenv("APP_MEDIA_PUBLIC_URL", "").rstrip("/")
    if not re.fullmatch(r"https://(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}", origin):
        raise BusinessException("请配置私有素材公网 HTTPS 地址", 503)
    owned_path(record)
    if record.status != 1 or record.file_type not in {"image", "audio", "video"}:
        raise BusinessException("素材不可用", 404)
    token = _signer().sign(f"{record.user_id}.{record.id}")
    # Use the request logger's redacted signature field.
    return f"{origin}/api/upload/provider-input/{record.id}?" + urlencode({"sig": token})


def provider_owner(file_id, ticket):
    from django.core.signing import BadSignature
    try:
        owner, bound_id = _signer().unsign(ticket, max_age=600).split(".")
        if bound_id != str(file_id) or not owner.isdecimal():
            raise ValueError
        return int(owner)
    except (BadSignature, ValueError):
        raise BusinessException("素材链接无效或已过期", 404) from None


def enabled():
    return app_enabled() or (os.getenv('APP_ENV') == 'development' and bool(os.getenv('HISPEED_LOCAL_STORAGE_DIR')))


def _path(key):
    from ..utils.oss_util import OssUtil
    root = _root()
    path = (root / key).resolve()
    if not path.is_relative_to(root) or path != root / key or not OssUtil.OBJECT_KEY_PATTERN.fullmatch(key):
        raise ValueError('Invalid private object key')
    return path


def prepare_upload(*, user_id, file_type, suffix):
    key = f'hidata_ai/users/{user_id}/{file_type}s/{uuid4().hex}{suffix}'
    target = _path(key)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return {'key': key, 'file_name': target.name, 'url': None}


def upload_stream(stream, key, content_length):
    target = _path(key)
    temporary = target.with_suffix('.part')
    try:
        stream.seek(0)
        with temporary.open('xb') as dest:
            os.chmod(temporary, 0o600)
            count = 0
            while data := stream.read(65536):
                count += len(data)
                if count > content_length: raise ValueError('File size changed during upload')
                dest.write(data)
            if count != content_length: raise ValueError('File size changed during upload')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def remove_file(record):
    if is_local(record):
        delete(record.storage_path)
    else:
        from ..utils.oss_util import oss_util
        oss_util.delete_object(record.storage_path)


@contextmanager
def _download(client, url):
    # The container network may be IPv4-only even when the CDN publishes AAAA.
    # Pin validated addresses and retry only before streaming the response body.
    addresses = public_addresses(url.host)
    v4 = [addr for addr in addresses if ":" not in addr]
    v6 = [addr for addr in addresses if ":" in addr]
    candidates = v4[:2] + v6[:2]
    with ExitStack() as stack:
        for index, address in enumerate(candidates):
            try:
                response = stack.enter_context(client.stream(
                    "GET", url.copy_with(host=address), headers={"Host": url.netloc.decode()},
                    extensions={"sni_hostname": url.host},
                ))
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if index + 1 == len(candidates):
                    raise
                continue
            yield response
            return
    raise ValueError("Remote host has no public address")


def persist(*, user_id, file_type, suffix, source_url=None, base64_content=None, verified_local_path=None):
    from ..utils.oss_util import OssUtil
    maximum, content_types = OssUtil._get_remote_download_policy(file_type)
    key = f'hidata_ai/users/{user_id}/{file_type}s/{uuid4().hex}{suffix}'
    target = _path(key);target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_suffix('.part')
    content_type = {'image': 'image/png', 'video': 'video/mp4', 'audio': 'audio/mpeg'}[file_type]
    try:
        total = 0
        with temporary.open('xb') as stream:
            os.chmod(temporary, 0o600)
            if source_url:
                current = httpx.URL(source_url); started = time.monotonic()
                with httpx.Client(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(30, connect=5)) as client:
                    for attempt in range(6):
                        if current.scheme != 'https' or current.username or current.password or current.port not in {None, 443}:
                            raise ValueError('Invalid output URL')
                        with _download(client, current) as response:
                            if response.status_code in {301, 302, 303, 307, 308}:
                                current = httpx.URL(urljoin(str(current), response.headers['Location']));continue
                            response.raise_for_status()
                            content_type = OssUtil._validate_remote_content_type(response.headers.get('content-type', ''), content_types)
                            for chunk in response.iter_bytes():
                                total += len(chunk)
                                if total > maximum or time.monotonic() - started > 120: raise ValueError('Output too large or slow')
                                stream.write(chunk)
                            break
                    else: raise ValueError('Too many output redirects')
            elif verified_local_path:
                with verified_local_path.open('rb') as source:
                    while chunk := source.read(65536):
                        total += len(chunk)
                        if total > maximum: raise ValueError('Output too large')
                        stream.write(chunk)
            else:
                data = base64.b64decode(base64_content.split(',', 1)[-1], validate=True)
                total = len(data)
                if total > maximum: raise ValueError('Output too large')
                stream.write(data)
            if not total: raise ValueError('Output is empty')
        resolved_suffix = OssUtil.REMOTE_CONTENT_TYPE_SUFFIXES.get(content_type, suffix)
        final = target.with_suffix(resolved_suffix);temporary.replace(final)
        return {'key': str(final.relative_to(_root())),
                'file_name': final.name, 'file_size': total, 'file_ext': resolved_suffix,
                'mime_type': content_type, 'storage_type': 'local', 'url': None}
    except BaseException:
        temporary.unlink(missing_ok=True);raise


def delete(key):
    _path(key).unlink(missing_ok=True)


def open_object(key, byte_range=None):
    class Body:
        def __init__(self):
            self.stream = _path(key).open('rb'); self.remaining = None
            if byte_range:
                start, end = map(int, byte_range.removeprefix('bytes=').split('-'))
                self.stream.seek(start);self.remaining = end - start + 1
        def iter_bytes(self):
            while self.remaining is None or self.remaining:
                chunk = self.stream.read(min(65536, self.remaining) if self.remaining is not None else 65536)
                if not chunk: break
                if self.remaining is not None:self.remaining -= len(chunk)
                yield chunk
        def close(self):self.stream.close()
    return Body()
