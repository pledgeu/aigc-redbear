"""Trusted internal execution for administrator-published compatible image connectors."""
import base64
import binascii
import hmac
import ipaddress
import json
from io import BytesIO
from typing import Literal
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, Header
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers.open_image_protocol import (
    ImageConnectionSnapshot, credential_cipher, image_parameters,
)
from applications.shared.isolated_dns import IsolatedDNSResolver, DNSLookupError

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_RESPONSE = (MAX_IMAGE_BYTES * 4 // 3) + 65536
PROBE_LIMIT = 2 * 1024 * 1024
_dns_resolver = IsolatedDNSResolver(maximum=4)


def service_auth(x_service_secret: str = Header(default="")):
    expected = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
    if not expected or not hmac.compare_digest(expected.encode(), x_service_secret.encode()):
        raise BusinessException("内部服务认证失败", 403)


router = APIRouter(prefix="/internal/open-image", dependencies=[Depends(service_auth)],
                   include_in_schema=False)


class ProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection: ImageConnectionSnapshot


class GenerateRequest(ProbeRequest):
    prompt: str = Field(min_length=1, max_length=20000)
    size: str = "1024x1024"
    quality: str | None = None


def _credential(conn):
    try:
        if conn.secret_ref:
            token = get_env(conn.secret_ref, "")
        else:
            cipher = credential_cipher(get_env("HIDATA_OPEN_IMAGE_MASTER_KEY", ""))
            token = cipher.decrypt(conn.encrypted_key.get_secret_value().encode()).decode("ascii")
        if not token or not token.isascii() or not token.isprintable():
            raise ValueError
        return token
    except (ValueError, InvalidToken, UnicodeError):
        raise BusinessException("模型连接凭据尚未就绪", 503, submission_rejected=True) from None


def _public_address(host, *, timeout=3):
    # Pin the actual connection to a verified DNS result, retaining the hostname for TLS.
    try:
        addresses = [ipaddress.ip_address(value) for value in _dns_resolver.resolve(host, timeout=timeout)]
    except DNSLookupError as error:
        message = {"dns_busy": "图片连接域名解析繁忙", "dns_timeout": "图片连接域名解析超时，请稍后重试"}.get(error.code, "图片连接域名解析不可用")
        raise BusinessException(message, 503, submission_rejected=True) from None
    except (OSError, ValueError):
        addresses = []
    if not addresses or any(not addr.is_global or addr.is_multicast or addr.is_reserved or
        (addr.version == 6 and (addr not in ipaddress.IPv6Network("2000::/3") or addr.sixtofour or addr.teredo)) for addr in addresses):
        raise BusinessException("模型连接地址无法验证", 422, submission_rejected=True)
    return str(addresses[0])


@router.get("/resolver-status")
def resolver_status():
    """Internal service authentication applies; no hosts/credentials in metrics."""
    return success_response(data=_dns_resolver.stats())


def _request(conn, action: Literal["probe", "generate"], payload=None):
    probe = action == "probe"
    suffix = "/models" if probe else "/images/generations"
    target = httpx.URL(conn.base_url + suffix)
    address = _public_address(target.host)
    # Never forward a credential on redirects. A new client also prevents HTTP connection
    # reuse between TLS hostnames that happen to resolve to the same IP address.
    headers = {"Host": target.netloc.decode(), "Accept": "application/json",
               "Authorization": "Bearer " + _credential(conn)}
    max_bytes = PROBE_LIMIT if probe else MAX_IMAGE_RESPONSE
    try:
        with httpx.Client(follow_redirects=False, trust_env=False,
                          timeout=httpx.Timeout(15.0 if probe else 590.0, connect=10.0)) as client:
            with client.stream("GET" if probe else "POST", target.copy_with(host=address),
                               headers=headers, extensions={"sni_hostname":target.host},
                               **({} if probe else {"json": payload})) as response:
                if response.status_code != 200:
                    if response.status_code in {400, 401, 402, 403, 404, 422, 429}:
                        raise BusinessException("模型连接拒绝了请求", response.status_code,
                                                submission_rejected=True)
                    raise BusinessException("模型连接未返回可确认的结果", 502)
                content = bytearray()
                for part in response.iter_bytes(chunk_size=64*1024):
                    if len(content) + len(part) > max_bytes:
                        raise BusinessException("模型响应超出处理上限", 502)
                    content.extend(part)
        parsed = json.loads(content)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("data"), list):
            raise ValueError
        return parsed["data"]
    except (httpx.HTTPError, ValueError, UnicodeError):
        # A timeout, malformed response or network failure after POST is ambiguous.
        # Do not put upstream response bodies, addresses or credentials into diagnostics.
        raise BusinessException("模型连接未返回可确认的结果", 502) from None


@router.post("/probe")
def probe(request: ProbeRequest):
    rows = _request(request.connection, "probe")
    if not any(isinstance(row, dict) and row.get("id") == request.connection.upstream_model for row in rows):
        raise BusinessException("上游模型列表未包含配置的模型", 422)
    return success_response(data={"ok": True, "model_found": True})


@router.post("/generate")
def generate(request: GenerateRequest):
    try:
        params = image_parameters({"size":request.size, "quality":request.quality})
    except ValueError:
        raise BusinessException("模型输入规格无效", 422, submission_rejected=True) from None
    if not request.prompt.strip():
        raise BusinessException("提示词不能为空", 422, submission_rejected=True)
    rows = _request(request.connection, "generate", {
        "model": request.connection.upstream_model, "prompt": request.prompt, "n": 1, **params,
    })
    if len(rows) != 1 or not isinstance(rows[0], dict):
        raise BusinessException("模型没有返回预期的单张图片", 502)
    row = rows[0]
    if isinstance(row.get("b64_json"), str):
        try:
            raw = base64.b64decode(row["b64_json"], validate=True)
            if not raw or len(raw) > MAX_IMAGE_BYTES:
                raise ValueError
            with Image.open(BytesIO(raw)) as image:
                if image.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError
                file_format = image.format.lower()
                image.verify()
        except (ValueError, OSError, Image.DecompressionBombError, binascii.Error):
            raise BusinessException("模型图片数据无效", 502) from None
        output = {"b64_json": row["b64_json"], "verified_image_format": file_format}
    else:
        url = row.get("url")
        try:
            parsed = urlsplit(url) if isinstance(url, str) and len(url)<=8192 else None
            if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
                raise ValueError
        except ValueError:
            raise BusinessException("模型未返回有效图片", 502) from None
        # The Common storage worker validates the remote download target, file size and content.
        output = {"url":url}
    return success_response(data={"images":[output]})
