"""HiSpeed native API client. Do not send credentials to a response-provided URL."""
from __future__ import annotations

import hashlib
import re
import time
from collections import OrderedDict
from threading import Lock
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS
from applications.hidata_backend.shared.media.errors import MediaProcessingError
from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media
from applications.hidata_backend.shared.providers import hispeed

ORIGIN = hispeed.ENDPOINT.removesuffix("/api/open/v1")
COMPAT = "/api/compat/wavespeed/v3"
PUBLIC_MODEL = r"^[a-z0-9][a-z0-9._-]{0,99}$"
TASK_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
Role = Annotated[str, Field(pattern=(
    r"^(reference_image|first_frame|last_frame|reference_video|input_video|reference_audio|supplier_[A-Za-z][A-Za-z0-9_]{0,63})$"
))]
FileId = Annotated[int, Field(strict=True, gt=0, lt=2**63)]
MediaType = Literal["image", "video", "audio"]


class InputMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=8192)
    role: Role
    type: MediaType | None = None


class UploadedMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: FileId
    role: Role


class Generation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(pattern=PUBLIC_MODEL)
    prompt: str = Field(min_length=1, max_length=20000)
    parameters: dict = Field(default_factory=dict, max_length=100)


class QuoteInput(Generation):
    inputs: list[InputMedia] = Field(default_factory=list, max_length=50)


class QuotedGeneration(Generation):
    input_files: list[UploadedMedia] = Field(max_length=50)
    max_points: int = Field(strict=True, ge=0, lt=2**63)


def _key() -> str:
    key = (get_env("HISPEED_API_KEY") or "").strip()
    if not re.fullmatch(r"[!-~]+", key):
        raise BusinessException("请配置当前应用的 HISPEED_API_KEY", 503, submission_rejected=True)
    return key


def check_configuration() -> None:
    _key()


def _unknown():
    return BusinessException("HiSpeed 提交结果待核实，请勿重复提交", 424,
                             provider_error={"submission_uncertain": True})


def request(method, path, *, idempotency_key=None, **kwargs) -> dict:
    """One request only. A lost receipt is not evidence that submission failed."""
    headers = {"Authorization": "Bearer " + _key()}
    submitting = idempotency_key is not None
    if submitting:
        headers["Idempotency-Key"] = idempotency_key
    endpoint = ORIGIN if path.startswith(COMPAT + "/") else hispeed.ENDPOINT
    try:
        response = httpx.request(method, endpoint + path, headers=headers,
                                 trust_env=False, follow_redirects=False,
                                 timeout=httpx.Timeout(60 if method == "POST" else 12, connect=5), **kwargs)
    except PRE_SEND_ERRORS:
        raise BusinessException("HiSpeed 暂时无法连接", 503, submission_rejected=submitting) from None
    except httpx.HTTPError:
        if submitting:
            raise _unknown() from None
        raise BusinessException("HiSpeed 请求中断，请稍后重试", 502) from None
    try:
        body = response.json()
    except ValueError:
        body = None
    status = response.status_code
    error = body.get("error") if isinstance(body, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    if submitting:
        # Even a gateway error can carry an accepted ID. Save it before polling.
        task = body.get("task_id") if isinstance(body, dict) else None
        if isinstance(task, str) and re.fullmatch(TASK_ID, task):
            return body
        # The native API rejects a changed quotation before creating a task.
        # Other 409s may indicate an existing purchase on this same key.
        if not task and status == 409 and code == "budget_exceeded":
            raise BusinessException("HiSpeed 价格已变化，请重新确认报价", 422, submission_rejected=True)
        if task or status not in {400, 401, 402, 403, 404, 413, 415, 422, 429}:
            raise _unknown()
    if response.is_success and isinstance(body, dict):
        return body
    if status in {401, 403}:
        raise BusinessException("HiSpeed 密钥无效或权限不足", status, submission_rejected=submitting)
    if status == 402:
        message = "HiSpeed 密钥可用消费额度不足" if code == "key_spend_limit_exceeded" else "HiSpeed 额度不足"
        raise BusinessException(message, 402, submission_rejected=submitting,
                                provider_error={"error_code": "PROVIDER_BALANCE_INSUFFICIENT"})
    if method == "POST" and status in {400, 404, 413, 415, 422}:
        # Native errors can include prompts, signed URLs and account data.
        message = "HiSpeed 未接受请求，请核对模型、参数和素材"
        if status == 413:
            message = "HiSpeed 参考素材超过大小限制或存储空间不足"
        elif status == 415:
            message = "HiSpeed 不支持该素材格式，请检查文件内容与扩展名"
        elif code == "invalid_file_type":
            message = "HiSpeed 参考素材类型与模型要求不符"
        elif code == "model_not_found":
            message = "HiSpeed 模型不可用，请刷新模型目录后重新选择"
        raise BusinessException(message, status if status in {413, 415} else 422, submission_rejected=submitting)
    if status == 429:
        raise BusinessException("HiSpeed 请求过于频繁，请稍后重试", 429, submission_rejected=submitting)
    raise BusinessException("HiSpeed 暂未返回可用结果，请稍后重试", 502)


def catalog() -> dict:
    try:
        check_configuration()
    except BusinessException:
        return {"items": []}
    try:
        result = request("GET", "/models")
    except BusinessException as exc:
        if exc.status_code in {401, 403}:
            return {"items": []}
        raise
    items = result.get("items")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise BusinessException("HiSpeed 模型目录响应无效", 502)
    return {"items": items}


# Match HiSpeed's /files MIME/extension pairs. The input is a short-lived
# signed media URL. Neither its filename nor its query goes to HiSpeed.
_MEDIA = {
    "image": (30, {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
                   ".webp": "image/webp", ".bmp": "image/bmp", ".heic": "image/heic", ".heif": "image/heif",
                   ".tiff": "image/tiff", ".tif": "image/tiff"}),
    "audio": (50, {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4"}),
    "video": (200, {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime"}),
}


# Quote preview and creation each validate file ownership and re-fetch the
# signed file. Reuse only the validated HiSpeed file ID, never a price or URL.
_RECEIPTS: OrderedDict[bytes, tuple[float, int]] = OrderedDict()
_RECEIPT_LOCK = Lock()


def _receipt_key(url, stream):
    parsed = urlsplit(url)
    if not re.fullmatch(r"/hidata_ai/users/[1-9][0-9]*/(?:images|videos|audios)/[a-f0-9]{32}\.[a-z0-9]{1,10}", parsed.path):
        return None
    digest = hashlib.sha256((_key() + "\0" + parsed.netloc + parsed.path).encode())
    stream.seek(0)
    hashlib.file_digest(stream, lambda: digest)
    return digest.digest()


def _upload(file: InputMedia) -> dict:
    try:
        suffix = PurePosixPath(urlsplit(file.url).path).suffix.lower()
        media = next((kind for kind, (_, types) in _MEDIA.items() if suffix in types), None)
        if not media or (file.type and file.type != media):
            raise BusinessException("HiSpeed 参考素材格式无效", 422)
        limit, types = _MEDIA[media]
        with TemporaryFile() as stream:
            download_public_media(file.url, destination=stream, max_bytes=limit * 1024 * 1024,
                                  timeout_seconds=60, label="HiSpeed 参考素材")
            size = stream.tell()
            if not size:
                raise BusinessException("HiSpeed 参考素材为空", 422)
            key = _receipt_key(file.url, stream)
            if key is not None:
                with _RECEIPT_LOCK:
                    cached = _RECEIPTS.get(key)
                    if cached and cached[0] > time.monotonic():
                        return {"file_id": cached[1], "role": file.role}
            stream.seek(0)
            uploaded = request("POST", "/files", files={"file": ("input" + suffix, stream, types[suffix])})
    except MediaProcessingError as exc:
        message = ("HiSpeed 暂时无法下载参考素材，请检查素材链接是否过期" if exc.status_code >= 500
                   else "HiSpeed 无法读取参考素材，请检查链接和文件大小")
        raise BusinessException(message, exc.status_code) from None
    except (OSError, ValueError):
        raise BusinessException("HiSpeed 暂时无法读取参考素材", 503) from None
    file_id = uploaded.get("file_id")
    reported_size = uploaded.get("size_bytes", size)
    if (type(file_id) is not int or not 0 < file_id < 2**63 or uploaded.get("type") != media
            or type(reported_size) is not int or reported_size != size
            or uploaded.get("mime_type", types[suffix]) != types[suffix]):
        raise BusinessException("HiSpeed 素材上传回执无效", 502)
    if key is not None:
        with _RECEIPT_LOCK:
            _RECEIPTS[key] = (time.monotonic() + 300, file_id)
            _RECEIPTS.move_to_end(key)
            if len(_RECEIPTS) > 256:
                _RECEIPTS.popitem(last=False)
    return {"file_id": file_id, "role": file.role}


def prepare_quote(body: dict) -> dict:
    """Upload references once. Freeze the exact body used to authorize spending."""
    check_configuration()
    try:
        payload = QuoteInput.model_validate(body)
    except ValidationError:
        raise BusinessException("HiSpeed 报价参数无效", 422) from None
    data = payload.model_dump(exclude={"inputs"})
    data["input_files"] = [_upload(item) for item in payload.inputs]
    quote = request("POST", "/quotes", json=data)
    points = quote.get("quoted_points")
    if type(points) is not int or not 0 <= points < 2**63:
        raise BusinessException("HiSpeed 报价回执无效", 502)
    return {"request": {**data, "max_points": points}, "quoted_points": points}
