"""Validate and normalize subtitle masks before starting paid inference."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3
from PIL import Image, ImageChops, ImageFilter, UnidentifiedImageError

from applications.hidata_backend.shared.media.errors import (
    MediaProcessingError as BusinessException,
)

MAX_MASK_BYTES = 8 * 1024 * 1024
MAX_MASK_PIXELS = 16_777_216
MAX_MASK_COVERAGE = 0.35
INLINE_MASK_PREFIX = "data:image/png;base64,"


def load_subtitle_mask(value: str) -> bytes:
    if value.startswith(INLINE_MASK_PREFIX):
        encoded = value[len(INLINE_MASK_PREFIX) :]
        if len(encoded) > 4 * ((MAX_MASK_BYTES + 2) // 3):
            raise BusinessException("字幕蒙版超过8MB", 400)
        try:
            return base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise BusinessException("字幕蒙版Base64编码无效", 400) from exc
    return download_subtitle_mask(value)


def mask_settings(options: dict) -> tuple[int, tuple[int, int] | None]:
    padding = options.get("mask_padding", 2)
    if type(padding) is not int or not 0 <= padding <= 8:
        raise BusinessException("蒙版扩展像素必须是0到8之间的整数", 400)
    width, height = options.get("source_width"), options.get("source_height")
    if width is None and height is None:
        return padding, None
    if any(
        type(value) is not int or not 16 <= value <= 8192 for value in (width, height)
    ):
        raise BusinessException("请同时提供正确的原视频宽度和高度", 400)
    return padding, (width, height)


def normalize_subtitle_mask(
    content: bytes,
    *,
    padding: int = 2,
    expected_size: tuple[int, int] | None = None,
) -> tuple[bytes, dict]:
    if not content or len(content) > MAX_MASK_BYTES:
        raise BusinessException("字幕蒙版为空或超过8MB", 400)
    mask_settings({"mask_padding": padding})
    try:
        with Image.open(io.BytesIO(content)) as image:
            width, height = image.size
            if (
                not (16 <= width <= 8192 and 16 <= height <= 8192)
                or width * height > MAX_MASK_PIXELS
            ):
                raise BusinessException("字幕蒙版尺寸不受支持", 400)
            if expected_size is not None and image.size != expected_size:
                raise BusinessException(
                    "字幕蒙版尺寸与原视频不一致，请重新制作，不能拉伸蒙版", 400
                )
            if (
                image.format not in {"PNG", "JPEG", "WEBP"}
                or getattr(image, "n_frames", 1) != 1
            ):
                raise BusinessException("字幕蒙版需要单帧PNG、JPEG或WebP图片", 400)
            rgba = image.convert("RGBA")
            if rgba.getchannel("A").getextrema() != (255, 255):
                raise BusinessException(
                    "字幕蒙版不能包含透明区域，请使用黑底白色擦除区域", 400
                )
            red, green, blue, _ = rgba.split()
            if (
                max(
                    ImageChops.difference(red, green).getextrema()[1],
                    ImageChops.difference(red, blue).getextrema()[1],
                )
                > 8
            ):
                raise BusinessException("请上传黑白字幕蒙版，不能用彩色原图代替", 400)
            # Preserve the full-resolution coordinate system, including edges.
            mask = red.point(lambda value: 255 if value >= 128 else 0)
            if padding:
                mask = mask.filter(ImageFilter.MaxFilter(2 * padding + 1))
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        ValueError,
    ) as exc:
        raise BusinessException("字幕蒙版无法解码，请重新导出为PNG", 400) from exc
    white_pixels = mask.histogram()[255]
    coverage = white_pixels / (width * height)
    if not white_pixels:
        raise BusinessException("字幕蒙版没有白色擦除区域", 400)
    if coverage > MAX_MASK_COVERAGE:
        raise BusinessException("字幕擦除区域超过画面的35%，请缩小范围或分段处理", 400)
    output = io.BytesIO()
    mask.save(output, format="PNG")
    normalized = output.getvalue()
    return normalized, {
        "width": width,
        "height": height,
        "padding": padding,
        "coverage": round(coverage, 6),
        "bbox": list(mask.getbbox()),
        "sha256": hashlib.sha256(normalized).hexdigest(),
        "source_size_checked": expected_size is not None,
    }


def download_subtitle_mask(url: str) -> bytes:
    return download_public_media(url, max_bytes=MAX_MASK_BYTES)


def download_public_media(
    url: str,
    *,
    destination=None,
    max_bytes: int = MAX_MASK_BYTES,
    timeout_seconds: int = 15,
    label: str = "字幕蒙版",
) -> bytes:
    """Bounded HTTPS download with DNS-pinned public addresses and no cookies."""
    deadline = time.monotonic() + timeout_seconds
    for _ in range(4):
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.port not in (None, 443)
            ):
                raise ValueError("Invalid HTTPS URL")
            addresses = socket.getaddrinfo(
                parsed.hostname, 443, type=socket.SOCK_STREAM
            )
            if not addresses or any(
                not ipaddress.ip_address(item[4][0]).is_global for item in addresses
            ):
                raise ValueError("Non-public destination")
        except (ValueError, socket.gaierror) as exc:
            raise BusinessException(f"{label}需要可访问的公网HTTPS地址", 400) from exc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        # Resolve once, then connect to the validated address while preserving
        # TLS SNI and certificate hostname verification (no DNS rebinding).
        pool = urllib3.HTTPSConnectionPool(
            addresses[0][4][0],
            port=443,
            server_hostname=parsed.hostname,
            assert_hostname=parsed.hostname,
            cert_reqs="CERT_REQUIRED",
            ca_certs=certifi.where(),
            timeout=urllib3.Timeout(connect=min(5, remaining), read=min(5, remaining)),
        )
        response = None
        try:
            target = parsed.path or "/"
            if parsed.query:
                target += "?" + parsed.query
            response = pool.request(
                "GET",
                target,
                headers={"Host": parsed.hostname, "Accept-Encoding": "identity"},
                preload_content=False,
                redirect=False,
                retries=False,
            )
            if response.status in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    raise BusinessException(f"{label}下载地址无效", 400)
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise BusinessException(f"{label}下载失败，请检查链接是否过期", 503)
            content = bytearray()
            size = 0
            while True:
                if time.monotonic() > deadline:
                    raise BusinessException(f"{label}下载超时", 503)
                chunk = response.read(65536, decode_content=False)
                if not chunk:
                    return bytes(content)
                size += len(chunk)
                if size > max_bytes:
                    raise BusinessException(
                        f"{label}超过{max_bytes // (1024 * 1024)}MB", 400
                    )
                if destination is None:
                    content.extend(chunk)
                else:
                    destination.write(chunk)
        except urllib3.exceptions.HTTPError as exc:
            raise BusinessException(f"{label}暂时无法下载，请稍后重试", 503) from exc
        finally:
            if response is not None:
                response.close()
            pool.close()
    raise BusinessException(f"{label}下载超时或重定向过多", 503)
