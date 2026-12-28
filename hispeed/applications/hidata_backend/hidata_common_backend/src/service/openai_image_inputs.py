"""Normalize OpenAI edit inputs before the existing upload and generation pipeline."""
import base64
import binascii
import hashlib
from io import BytesIO
import json
import time
from urllib.parse import urljoin

import httpx
from PIL import Image, UnidentifiedImageError
from starlette.datastructures import Headers, UploadFile

from applications.shared.public_dns import public_addresses
from . import open_platform_service as native

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_REQUEST_BYTES = 64 * 1024 * 1024
FORM_OPTIONS = {'n', 'output_compression', 'partial_images', 'max_points'}
FORM_FLAGS = {'stream'}


def invalid(field, message='图片输入格式或内容无效'):
    raise native.OpenError(422, 'invalid_image_input', message, details={'param': field})


def reference(value, field):
    if not isinstance(value, dict) or set(value) - {'file_id', 'image_url'} or len(value) != 1:
        invalid(field)
    if 'file_id' in value:
        identifier = str(value['file_id']).removeprefix('file-').lstrip('0')
        if len(identifier) > 19 or not identifier.isascii() or not identifier.isdecimal() or int(identifier) > 2**63 - 1:
            invalid(field)
        return {'file_id': int(identifier)}
    url = value.get('image_url')
    if not isinstance(url, str) or len(url) > 28 * 1024 * 1024:
        invalid(field)
    return {'image_url': url}


def remote_image(url):
    try:
        target = httpx.URL(url)
    except (httpx.InvalidURL, ValueError):
        invalid('images', '图片地址格式无效')
    started = time.monotonic()
    raw = bytearray()
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(10, connect=5)) as client:
        for _ in range(4):
            if target.scheme != 'https' or not target.host or target.username or target.password or target.fragment or target.port not in {None, 443}:
                invalid('images', '图片地址须为公网 HTTPS 地址')
            try:
                address = public_addresses(target.host)[0]
                with client.stream('GET', target.copy_with(host=address),
                                   headers={'Host': target.netloc.decode()},
                                   extensions={'sni_hostname': target.host}) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        target = httpx.URL(urljoin(str(target), response.headers['location']))
                        continue
                    response.raise_for_status()
                    for chunk in response.iter_bytes(65536):
                        raw.extend(chunk)
                        if len(raw) > MAX_IMAGE_BYTES or time.monotonic() - started > 20:
                            invalid('images', '图片超过大小或下载时间限制')
                    return bytes(raw)
            except (httpx.HTTPError, ValueError, KeyError):
                invalid('images', '无法读取公网图片地址')
    invalid('images', '图片地址重定向次数过多')


def materialize(item, field):
    if isinstance(item, UploadFile):
        raw = item.file.read(MAX_IMAGE_BYTES + 1)
        item.file.seek(0)
    elif 'file_id' in item:
        return item
    else:
        url = item['image_url']
        if url.startswith('data:'):
            try:
                prefix, encoded = url.split(',', 1)
                if prefix not in {'data:image/png;base64', 'data:image/jpeg;base64', 'data:image/webp;base64'}:
                    invalid(field)
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error):
                invalid(field)
        else:
            raw = remote_image(url)
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        invalid(field, '单张图片不得超过 20 MiB')
    try:
        with Image.open(BytesIO(raw)) as picture:
            if picture.format not in {'PNG', 'JPEG', 'WEBP'}:
                invalid(field, '图片须为 PNG、JPEG 或 WebP')
            fmt, size = picture.format, picture.size
            if picture.width * picture.height > Image.MAX_IMAGE_PIXELS:
                invalid(field, '图片像素超过解码上限')
            picture.verify()
        transparent = False
        if field == 'mask' and fmt == 'PNG':
            # Pillow requires verify() before any pixel reads. Reopen the
            # verified buffer to inspect the alpha channel of the mask.
            with Image.open(BytesIO(raw)) as mask:
                transparent = mask.mode in {'RGBA', 'LA'} and mask.getextrema()[-1][0] < 255
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        invalid(field)
    return {'raw': raw, 'format': fmt.lower(), 'size': size, 'transparent': transparent,
            'sha256': hashlib.sha256(raw).hexdigest()}


def upload(asset):
    mime = 'image/' + asset['format']
    return UploadFile(BytesIO(asset['raw']), filename='input.' + asset['format'],
                      headers=Headers({'content-type': mime}))


async def parse(request):
    content_type = request.headers.get('content-type', '').split(';', 1)[0].lower()
    if content_type == 'application/json':
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            invalid('images')
        if not isinstance(body, dict):
            invalid('images')
        values = dict(body)
        images = values.pop('images', None)
        if not isinstance(images, list) or not 1 <= len(images) <= 16:
            invalid('images', '请提供 1 至 16 张图片')
        images = [reference(value, 'images') for value in images]
        ids = [item['file_id'] for item in images if 'file_id' in item]
        if len(ids) != len(set(ids)):
            invalid('images', '输入文件重复')
        mask = values.pop('mask', None)
        if mask is not None:
            mask = reference(mask, 'mask')
            if mask.get('file_id') in ids:
                invalid('mask', '蒙版不能与输入图片使用同一文件 ID')
        return values, images, mask
    if content_type != 'multipart/form-data':
        invalid('image', '请使用 multipart/form-data 或 application/json')
    form = await request.form(max_files=17, max_fields=24, max_part_size=65536)
    images, masks, values = [], [], {}
    for field, value in form.multi_items():
        if field in {'image', 'image[]'} and isinstance(value, UploadFile):
            images.append(value)
        elif field == 'mask' and isinstance(value, UploadFile):
            masks.append(value)
        elif isinstance(value, str) and field not in values:
            if field in FORM_OPTIONS:
                try:
                    value = json.loads(value)
                except ValueError:
                    invalid(field)
            elif field in FORM_FLAGS:
                if value not in {'true', 'false'}:
                    invalid(field)
                value = value == 'true'
            values[field] = value
        else:
            invalid(field)
    if not 1 <= len(images) <= 16 or len(masks) > 1:
        invalid('image', '请提供 1 至 16 张图片和至多一张蒙版')
    return values, images, masks[0] if masks else None
