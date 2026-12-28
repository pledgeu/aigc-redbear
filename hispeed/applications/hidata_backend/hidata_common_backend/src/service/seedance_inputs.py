"""Bounded URL/Base64 imports into the existing application-owned file store."""
import base64
import binascii
import re
from io import BytesIO
import tempfile
import time
from urllib.parse import urljoin

import httpx
from starlette.datastructures import Headers, UploadFile

from applications.shared.public_dns import public_addresses
from .open_platform_service import OpenError

MAX_REQUEST_BYTES = 64 * 1024**2
LIMITS = {"image": 30 * 1024**2 - 1, "audio": 15 * 1024**2, "video": 200 * 1024**2}
FORMATS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/bmp": ".bmp",
    "image/tiff": ".tiff", "image/gif": ".gif", "image/heic": ".heic", "image/heif": ".heif",
    "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mpeg": ".mp3",
    "video/mp4": ".mp4", "video/quicktime": ".mov"}


ALIASES = {"image/jpg": "image/jpeg", "image/tif": "image/tiff", "audio/mp3": "audio/mpeg",
           "audio/wave": "audio/wav", "video/mov": "video/quicktime"}


def source_id(url, kind):
    if not isinstance(url, str) or not url:
        invalid()
    if url.startswith("asset://"):
        match = re.fullmatch(r"asset://([1-9][0-9]{0,18})", url)
        if not match or int(match[1]) >= 2**63:
            invalid("请使用当前应用上传后获得的 asset://<file_id>，不支持跨账号素材库引用")
        return int(match[1])
    if url.startswith("data:") and kind == "video":
        invalid("视频输入不支持 Base64，请使用 URL 或当前应用素材")
    return None


def invalid(message="素材格式无效，请使用公网 URL、图片/音频 Base64 或本应用 file_id"):
    raise OpenError(422, "invalid_seedance_input", message)


def fetch(url, kind):
    try:
        target = httpx.URL(url)
    except (ValueError, httpx.InvalidURL):
        invalid("素材 URL 格式无效")
    stream = tempfile.SpooledTemporaryFile(max_size=1024**2)
    start, count = time.monotonic(), 0
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(15, connect=5)) as client:
            for _ in range(4):
                if (target.scheme not in {"http", "https"} or not target.host or target.username or target.password
                        or target.fragment or target.port not in {None, 80 if target.scheme == "http" else 443}):
                    invalid("素材 URL 须为公网 HTTP/HTTPS 地址")
                address = public_addresses(target.host)[0]
                with client.stream("GET", target.copy_with(host=address), headers={"Host": target.netloc.decode()},
                        extensions={"sni_hostname": target.host}) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        target = httpx.URL(urljoin(str(target), response.headers["location"]))
                        continue
                    response.raise_for_status()
                    mime = response.headers.get("content-type", "").split(";", 1)[0].lower()
                    mime = ALIASES.get(mime, mime)
                    # Some object stores serve binary/octet-stream. Infer only
                    # from an allowlisted extension; the uploader checks bytes.
                    if mime in {"", "application/octet-stream", "binary/octet-stream"}:
                        path = target.path.lower()
                        mime = next((m for m, ext in FORMATS.items() if path.endswith(ext)), "")
                        if path.endswith((".jpeg", ".tif")):
                            mime = "image/jpeg" if path.endswith(".jpeg") else "image/tiff"
                    for chunk in response.iter_bytes(65536):
                        count += len(chunk)
                        if count > LIMITS[kind] or time.monotonic() - start > 60:
                            invalid("素材超过文件大小或下载时间限制")
                        stream.write(chunk)
                    stream.seek(0)
                    return stream, mime
        invalid("素材 URL 重定向次数过多")
    except (httpx.HTTPError, ValueError, KeyError, OSError):
        stream.close()
        invalid("无法读取公网素材地址")
    except BaseException:
        stream.close()
        raise


def materialize(url, kind):
    if not isinstance(url, str) or len(url) > MAX_REQUEST_BYTES:
        invalid()
    if url.startswith("asset://"):
        invalid("请使用当前应用素材 ID")
    if url.startswith("data:"):
        if kind == "video":
            invalid("官方视频输入不支持 Base64，请使用 URL 或 file_id")
        try:
            prefix, encoded = url.split(",", 1)
            if not prefix.startswith("data:") or not prefix.endswith(";base64"):
                invalid()
            mime = prefix[5:-7]
            mime = ALIASES.get(mime, mime)
            if mime not in FORMATS or not mime.startswith(kind + "/") or len(encoded) > ((LIMITS[kind] + 2) // 3) * 4:
                invalid()
            data = base64.b64decode(encoded, validate=True)
            if not 0 < len(data) <= LIMITS[kind]:
                invalid("素材内容为空或超过大小限制")
            stream = BytesIO(data)
        except (ValueError, binascii.Error):
            invalid("素材 Base64 编码无效")
    else:
        stream, mime = fetch(url, kind)
    if mime not in FORMATS or not mime.startswith(kind + "/"):
        stream.close()
        invalid("素材真实类型与指定类型不匹配")
    return UploadFile(stream, filename="seedance-input" + FORMATS[mime], headers=Headers({"content-type": mime}))
