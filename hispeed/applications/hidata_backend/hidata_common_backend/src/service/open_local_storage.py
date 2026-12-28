"""Explicit development-only private media storage for a runnable localhost product.

Production continues using OSS. File ownership/visibility and output rows remain
the existing records; no public directory or anonymous file route exists.
"""
from pathlib import Path
from uuid import uuid4
import base64
import os
import time
from urllib.parse import urljoin

import httpx
from applications.shared.public_dns import public_addresses


def enabled():
    return os.getenv('APP_ENV') == 'development' and bool(os.getenv('HISPEED_LOCAL_STORAGE_DIR'))


def _path(key):
    if not enabled(): raise ValueError('Local HiSpeed storage is disabled')
    root = Path(os.environ['HISPEED_LOCAL_STORAGE_DIR']).resolve()
    path = root / key
    if (not key.startswith('hidata_ai/users/') or any(part in {'', '.', '..'} for part in key.split('/'))
            or path.resolve() != path or not path.is_relative_to(root)):
        raise ValueError('Invalid private object key')
    return path


def prepare_upload(*, user_id, file_type, suffix):
    key = f'hidata_ai/users/{user_id}/{file_type}s/{uuid4().hex}{suffix}'
    target = _path(key)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return {'key': key, 'file_name': target.name, 'url': None}


def upload_stream(stream, key, content_length):
    target = _path(key)
    temporary = target.with_name(f".{uuid4().hex}.part")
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
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def remove_file(record):
    if record.storage_type == 'local' and (record.metadata or {}).get('hispeed_local'):
        delete(record.storage_path)
        if (record.metadata or {}).get("dreamkey_oss_copy"):
            from ..utils.oss_util import oss_util
            oss_util.delete_object(record.storage_path)
    else:
        from ..utils.oss_util import oss_util
        oss_util.delete_object(record.storage_path)


def persist(*, user_id, file_type, suffix, source_url=None, base64_content=None, verified_local_path=None):
    from ..utils.oss_util import OssUtil
    maximum, content_types = OssUtil._get_remote_download_policy(file_type)
    key = f'hidata_ai/users/{user_id}/{file_type}s/{uuid4().hex}{suffix}'
    target = _path(key);target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_name(f".{uuid4().hex}.part")
    content_type = {'image': 'image/png', 'video': 'video/mp4', 'audio': 'audio/mpeg'}[file_type]
    try:
        total = 0
        with temporary.open('xb') as stream:
            os.chmod(temporary, 0o600)
            if source_url:
                current = httpx.URL(source_url); started = time.monotonic()
                with httpx.Client(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(30, connect=5)) as client:
                    for _ in range(6):
                        if current.scheme != 'https' or current.username or current.password or current.port not in {None, 443}:
                            raise ValueError('Invalid output URL')
                        address = public_addresses(current.host)[0]
                        with client.stream('GET', current.copy_with(host=address), headers={'Host': current.netloc.decode()},
                                           extensions={'sni_hostname': current.host}) as response:
                            if response.status_code in {301, 302, 303, 307, 308}:
                                current = httpx.URL(urljoin(str(current), response.headers['Location']));continue
                            response.raise_for_status()
                            content_type = OssUtil._validate_remote_content_type(response.headers.get('content-type', ''), content_types)
                            expected = response.headers.get("content-length")
                            if expected is not None and not 0 < int(expected) <= maximum:
                                raise ValueError("Invalid output length")
                            for chunk in response.iter_bytes():
                                total += len(chunk)
                                if total > maximum or time.monotonic() - started > 120: raise ValueError('Output too large or slow')
                                stream.write(chunk)
                            if expected is not None:
                                wire = total if response.headers.get("content-encoding", "identity") == "identity" else response.num_bytes_downloaded
                                if wire != int(expected):
                                    raise ValueError("Incomplete output")
                            break
                    else: raise ValueError('Too many output redirects')
            elif verified_local_path:
                with verified_local_path.open('rb') as source:
                    while chunk := source.read(65536):
                        total += len(chunk)
                        if total > maximum: raise ValueError('Output too large')
                        stream.write(chunk)
            else:
                encoded = base64_content.split(',', 1)[-1]
                if len(encoded) > 4 * ((maximum + 2) // 3):
                    raise ValueError('Output too large')
                data = base64.b64decode(encoded, validate=True)
                total = len(data)
                if total > maximum: raise ValueError('Output too large')
                stream.write(data)
            if not total: raise ValueError('Output is empty')
        resolved_suffix = OssUtil.REMOTE_CONTENT_TYPE_SUFFIXES.get(content_type, suffix)
        final = target.with_suffix(resolved_suffix)
        os.link(temporary, final)
        return {'key': str(final.relative_to(Path(os.environ['HISPEED_LOCAL_STORAGE_DIR']).resolve())),
                'file_name': final.name, 'file_size': total, 'file_ext': resolved_suffix,
                'mime_type': content_type, 'storage_type': 'local', 'url': None}
    finally:
        temporary.unlink(missing_ok=True)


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
