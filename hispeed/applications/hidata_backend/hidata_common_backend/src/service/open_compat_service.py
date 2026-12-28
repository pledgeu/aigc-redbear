"""WaveSpeed-shaped requests and results backed by HiSpeed's existing paid task."""
import base64
import asyncio
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import math
import mimetypes
import os
import re
import time
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from django.core import signing
from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from applications.hidata_backend.shared.providers.dreamkey import WAVE_DEFAULTS
from ..config.django_config import django_db_connection
from ..config.settings import settings
from ..model.open_platform_model import OpenApiKey, OpenGeneration
from ..model.open_webhook_model import OpenWebhookConfig
from ..schema.open_platform_schema import GenerationRequest
from . import open_platform_service as native, open_generation_reads as reads, open_task_contract as tasks
from .open_compat_inputs import SEEDANCE_MODEL, SEEDANCE_REFERENCES, media_bindings, media_schema
from .open_protocols import PREFIX, SDK_BASE as SDK_BASE, SDK_PREFIX, flat_collision as _flat_collision

MEDIA_TTL_SECONDS = 300
MAX_BASE64_FILE_BYTES = 64 * 1024 * 1024
MAX_BASE64_TOTAL_BYTES = 64 * 1024 * 1024
BASE64_WINDOW_SECONDS = 3600
BASE64_MAX_CONVERSIONS = 5
BASE64_LEASE_SECONDS = 60
_encoding_slots = BoundedSemaphore(1)
STATUS = {"queued": "created", "running": "processing", "succeeded": "completed",
          "failed": "failed", "cancelled": "cancelled"}
PUBLIC_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
SEEDANCE_DEFAULTS = {("ratio" if k == "aspect_ratio" else k): v for k, v in WAVE_DEFAULTS.items()}


def public_model_id(path):
    name = path.removeprefix("hispeed/")
    if not PUBLIC_NAME.fullmatch(name):
        raise native.OpenError(404, "model_not_found", "模型未发布或路径无效")
    return name


def alias(name):
    from .seedance_public import model_id
    name = model_id(name)
    return "hispeed/" + name


def _active_caller(caller):
    key = OpenApiKey.objects.select_related("application", "budget").filter(
        pk=caller.key_id, active=True, application_id=caller.app_id,
        application__owner_id=caller.user_id, application__owner__status=1,
    ).first()
    if key is None:
        raise native.OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    return key


BINARY_SALT = "hispeed.compat.input.v1"
BINARY_TTL_SECONDS = 900


def upload_binary(caller, file, base):
    from starlette.datastructures import Headers
    from .open_platform_files import upload
    secret = _media_secret()
    # requests sends a two-part (name, stream) tuple without a MIME header.
    # Only supply a missing hint. The normal upload path still validates bytes.
    if not file.content_type or file.content_type == "application/octet-stream":
        mime = mimetypes.guess_type(file.filename or "")[0]
        if mime:
            file.headers = Headers({**file.headers, "content-type": mime})
    if (file.content_type or "").split("/")[0] not in {"image", "video", "audio"}:
        raise native.OpenError(415, "invalid_media", "请上传支持的图片、视频或音频文件")
    item = upload(caller, file)
    file_id = item["file_id"]
    token = signing.dumps({"user": caller.user_id, "app": str(caller.app_id), "key": str(caller.key_id),
                           "file": file_id}, key=secret, salt=BINARY_SALT)
    return {**item, "download_url": f"{base}/media/inputs/{file_id}/content?token={token}"}


def binary_record(file_id, token, caller=None):
    from .open_platform_files import application_file
    try:
        claims = signing.loads(token, key=_media_secret(), salt=BINARY_SALT, max_age=BINARY_TTL_SECONDS)
        owner = native.Caller(claims["user"], UUID(claims["app"]), UUID(claims["key"]))
        if claims["file"] != file_id or (caller and (caller.user_id, caller.app_id) != (owner.user_id, owner.app_id)):
            raise ValueError()
    except (signing.BadSignature, KeyError, ValueError, TypeError):
        raise native.missing() from None
    _active_caller(owner)
    return application_file(owner, file_id)


def _input_file_id(caller, url):
    from .open_upload_service import resolve_input_url
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise native.OpenError(422, "invalid_input_url", "素材地址格式无效") from None
    for prefix in (PREFIX, SDK_PREFIX):
        match = re.fullmatch(prefix + r"/media/inputs/([1-9][0-9]{0,18})/content", parsed.path)
        if match:
            token = parse_qs(parsed.query).get("token", [""])[0]
            return binary_record(int(match[1]), token, caller).pk
    return resolve_input_url(caller, url)


def _seedance_options(request):
    from applications.hidata_backend.shared.providers.dreamkey import prompt_options

    # Preserve historical prompt suffixes and explicit false / -1 values before
    # applying the flat API's defaults. The native and Ark APIs keep their own.
    try:
        prompt, params = prompt_options(request.prompt, request.parameters)
    except ValueError as exc:
        raise native.OpenError(422, "invalid_parameter", str(exc)) from None
    if not prompt:
        raise native.OpenError(422, "invalid_parameter", "请提供提示词")
    if (not params.get("draft_task_id") and not params.get("draft")
            and params.get("omni_reference_task_type") not in ("edit", "extend")):
        if any(item.role == "first_frame" for item in request.input_files):
            params.setdefault("ratio", "adaptive")
        params = {**SEEDANCE_DEFAULTS, **params}
    return request.model_copy(update={"prompt": prompt, "parameters": params})


def request_input(caller, model_path, body):
    values = dict(body)
    options = {}
    for field in ("enable_sync_mode", "enable_base64_output"):
        option = values.pop(field, False)
        if type(option) is not bool:
            raise native.OpenError(422, "invalid_option", "全局选项须为布尔值")
        options[field] = option
    name = public_model_id(model_path)
    model = native.caller_model(caller, name)
    if _flat_collision(model):
        raise native.OpenError(422, "native_protocol_required", "此模型含兼容协议保留参数，请通过原生 HiSpeed API 的 parameters 调用")
    prompt = values.pop("prompt", None)
    if prompt is None and model["task_type"] == "text_to_audio":
        prompt = values.pop("text", None)
    inputs = values.pop("input_files", [])
    if not isinstance(inputs, list):
        raise native.OpenError(422, "invalid_input_files", "素材列表格式无效")
    inputs = list(inputs)
    fields = {field: binding["role"] for binding in media_bindings(model) for field in binding["aliases"]}
    max_points = values.pop("max_points", None)
    seedance = model.get("id") == SEEDANCE_MODEL
    if seedance:
        if "aspect_ratio" in values:
            ratio = values.pop("aspect_ratio")
            if "ratio" in values and values["ratio"] != ratio:
                raise native.OpenError(422, "invalid_parameter", "aspect_ratio 与 ratio 不一致")
            values["ratio"] = ratio
        if values.keys() - fields.keys() - model["parameters"].keys():
            raise native.OpenError(422, "invalid_parameter", "Seedance 2.5 含不支持的参数，请按模型定义在顶层传入各字段")
        # Keep legacy image-only requests as references. The WaveSpeed pair
        # image + last_image was previously rejected as mixed reference/frame.
        if "image" in values and "last_image" in values:
            if "first_frame" in values or "first_frame_image" in values:
                raise native.OpenError(422, "invalid_parameter", "image 与首帧字段不能重复指定")
            values["first_frame"] = values.pop("image")
    for field, role in fields.items():
        if field not in values:
            continue
        urls = values.pop(field)
        if seedance and field in SEEDANCE_REFERENCES and urls == []:
            continue
        urls = [urls] if isinstance(urls, str) else urls
        if not isinstance(urls, list) or not urls or not all(isinstance(url, str) for url in urls):
            raise native.OpenError(422, "invalid_input_files", "素材须使用 HiSpeed 上传返回的地址")
        for url in urls:
            inputs.append({"file_id": _input_file_id(caller, url), "role": role})
    try:
        parsed = GenerationRequest(model=name, prompt=prompt, parameters=values, input_files=inputs, max_points=max_points)
    except ValidationError:
        raise native.OpenError(422, "invalid_request", "输入缺失或不符合模型定义") from None
    return (_seedance_options(parsed) if seedance else parsed), options


def _check_webhook(caller, options):
    enabled = OpenWebhookConfig.objects.filter(application_id=caller.app_id).order_by("-version").first()
    if enabled and enabled.enabled and any(options.values()):
        raise native.OpenError(422, "incompatible_options", "同步等待及 Base64 与当前应用的 Webhook 互斥")


@django_db_connection
@transaction.atomic
def create(caller, model_path, body, idempotency_key):
    _active_caller(caller)
    request_hash = hashlib.sha256(json.dumps({"model": public_model_id(model_path), "input": body},
        ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if idempotency_key:
        digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
        prior = OpenGeneration.objects.select_for_update().filter(application_id=caller.app_id, idempotency_digest=digest).first()
        if prior is not None and prior.snapshot.get("compat_request_hash") is not None:
            if prior.snapshot["compat_request_hash"] != request_hash:
                raise native.OpenError(409, "idempotency_conflict", "同一幂等键已用于不同的兼容请求")
            # An accepted request remains recoverable after its model or input ticket expires.
            return native.get(caller, tasks.number(prior.task)), prior.snapshot["compat_options"]
    parsed, options = request_input(caller, model_path, body)
    _check_webhook(caller, options)
    task = native.create(caller, parsed, idempotency_key)
    link = OpenGeneration.objects.select_for_update().get(application_id=caller.app_id, **{tasks.NUMBER_LOOKUP: task["task_id"]})
    previous = link.snapshot.get("compat_options")
    if previous is not None and previous != options:
        raise native.OpenError(409, "idempotency_conflict", "同一幂等键已用于不同的全局选项")
    if previous is None:
        link.snapshot = {**link.snapshot, "compat_options": options, "compat_request_hash": request_hash}
        link.save(update_fields=["snapshot"])
    return task, options


@django_db_connection
def get(caller, task_id):
    caller = native.access.bind(caller, _active_caller(caller))
    link = reads.details(caller).filter(**{tasks.NUMBER_LOOKUP: task_id}).first()
    if link is None:
        raise native.missing()
    return reads.one(link, caller), link.snapshot.get("compat_options", {})


@django_db_connection
def models(caller, server, *, prefix=PREFIX):
    result = []
    for model in native.caller_models(caller)["items"]:
        if model.get("modality") == "text" and (model.get("supplier") or {}).get("category") not in {"audio", "chat"}:
            continue
        parameter_schema = deepcopy(model.get("input_schema") or {"type": "object", "properties": model["parameters"]})
        defaulted = set(model["defaults"]) | {name for name, definition in parameter_schema.get("properties", {}).items()
                                                if isinstance(definition, dict) and "default" in definition}
        # This flat schema describes the form fields, not a projection of arbitrary
        # JSON Schema branches. Runtime removes global/media fields, applies model
        # defaults, and validates the full parameter_schema. Copying allOf/oneOf
        # here would make additionalProperties/count constraints reject valid runs.
        schema: dict = {"type": "object", "properties": {"prompt": {"type": "string", "minLength": 1, "maxLength": 20000},
                  **deepcopy(parameter_schema.get("properties", {})),
                  "enable_sync_mode": {"type": "boolean", "default": False},
                  "enable_base64_output": {"type": "boolean", "default": False},
                  "max_points": {"type": "integer", "minimum": 0, "maximum": 2**63 - 1}},
                  "required": ["prompt", *[name for name in parameter_schema.get("required", [])
                      if name not in defaulted]],
                  "x-hispeed-schema-scope": "form-fields; validate extracted parameters against input_schema after defaults"}
        for name, value in model["defaults"].items():
            if name in schema["properties"] and isinstance(schema["properties"][name], dict):
                schema["properties"][name].setdefault("default", value)
        media_schema(model, schema)
        if model["id"] == SEEDANCE_MODEL:
            props = schema["properties"]
            for name, value in SEEDANCE_DEFAULTS.items():
                if name in props:
                    props[name]["default"] = value
            if "ratio" in props:
                props["aspect_ratio"] = {**props["ratio"], "description": "文生与参考默认 16:9，首尾帧使用 adaptive"}
                props["ratio"].pop("default", None)
                props["ratio"]["description"] = "与 aspect_ratio 等价，同时指定时取值须一致"
            if "image" in props:
                props["image"]["description"] = "HiSpeed 上传的参考图，与 last_image 同传时作为首帧。单首帧请用 first_frame"
        collision = _flat_collision(model)
        result.append({"model_id": alias(model["id"]), "name": model["name"], "type": model["task_type"].replace("_", "-"),
            "description": model["description"], "base_price": None, "pricing_unit": "points",
            "model_version": model.get("model_version", 1), "input_schema": parameter_schema,
            "compatibility": {"available": not collision, "reason": "reserved_parameter_collision" if collision else None,
                              "native_api_path": "/api/open/v1/generations"},
            "file_inputs": model.get("file_inputs", {}),
            "api_schema": {"api_schemas": [] if collision else [{"type": "model_run", "method": "POST", "server": server,
                "api_path": prefix + "/" + alias(model["id"]), "request_schema": schema}]}})
    return result


@django_db_connection
def price(caller, body):
    if set(body) - {"model_id", "input"} or not isinstance(body.get("model_id"), str):
        raise native.OpenError(422, "invalid_request", "报价须指定 model_id 和 input")
    if not isinstance(body.get("input"), dict):
        raise native.OpenError(422, "pricing_input_required", "HiSpeed 以实际输入计算积分，请提供 input")
    parsed, options = request_input(caller, body["model_id"], body["input"])
    if any(options.values()):
        raise native.OpenError(422, "invalid_request", "报价输入只包含模型参数")
    quoted = native.quote(caller, parsed)
    return {"model_id": alias(parsed.model), "price": quoted["quoted_points"], "discount": 1,
            "currency": "POINTS", **quoted}


def _media_secret():
    secret = str(settings.GENERATION_QUOTE_SECRET or "")
    if len(secret) < 32:
        raise native.OpenError(503, "media_signing_unavailable", "媒体链接暂不可签发")
    return secret


def media_ticket(caller, task_id, file_id, *, seedance=False):
    return signing.dumps({"v": 1, "scope": "seedance-output" if seedance else "compat-output", "user": caller.user_id, "app": str(caller.app_id),
        "key": str(caller.key_id), "task": task_id, "file": file_id}, key=_media_secret(), salt="hispeed.compat.output.v1")


@django_db_connection
def ticket_download(token, task_id, file_id, range_header):
    try:
        payload = signing.loads(token, key=_media_secret(),
            salt="hispeed.compat.output.v1", max_age=86400)
        seedance = payload.get("scope") == "seedance-output"
        if not seedance:
            signing.loads(token, key=_media_secret(), salt="hispeed.compat.output.v1", max_age=MEDIA_TTL_SECONDS)
        if payload.get("v") != 1 or payload.get("scope") not in ("compat-output", "seedance-output") or payload.get("task") != task_id or payload.get("file") != file_id:
            raise ValueError()
        if type(payload.get("user")) is not int:
            raise ValueError()
        key_id = None if seedance and payload["key"] == "None" else UUID(payload["key"])
        caller = native.Caller(payload["user"], UUID(payload["app"]), key_id)
    except (signing.BadSignature, ValueError, TypeError, KeyError):
        raise native.missing() from None
    if caller.key_id is None:
        native.owned_app(caller.user_id, caller.app_id)
    else:
        caller = native.access.bind(caller, _active_caller(caller))
    if seedance:
        from .seedance_service import count_download
        count_download(caller, task_id, file_id)
    response = native.download(caller, task_id, file_id, range_header)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@django_db_connection
def _download(caller, task_id, file_id):
    caller = native.access.bind(caller, _active_caller(caller))
    return native.download(caller, task_id, file_id)


def _throttled(seconds):
    error = native.OpenError(429, "base64_rate_limited", "Base64 转换已达到限制，请保存首次转换结果", retryable=True)
    error.retry_after = max(1, math.ceil(seconds))
    return error


def _container_slot():
    """Keep the memory-intensive Base64 conversion limit at one per container."""
    path = os.environ.get("HISPEED_BASE64_LOCK")
    if not path:
        return None
    import fcntl
    # The Docker launcher supplies a path on the container's private tmpfs.
    # Never unlink a live lock. Closing the descriptor also works on process exit.
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(descriptor)
        if isinstance(exc, BlockingIOError):
            raise _throttled(1) from None
        raise
    return descriptor


@django_db_connection
@transaction.atomic
def _claim_conversion(caller, task_id, count_quota):
    link = OpenGeneration.objects.select_for_update().get(application_id=caller.app_id, **{tasks.NUMBER_LOOKUP: task_id})
    now = timezone.now().timestamp()
    state = link.snapshot.get("compat_base64", {})
    if state.get("lease_until", 0) > now:
        raise _throttled(state["lease_until"] - now)
    if count_quota and now - state.get("window_started", 0) < BASE64_WINDOW_SECONDS and state.get("count", 0) >= BASE64_MAX_CONVERSIONS:
        raise _throttled(state["window_started"] + BASE64_WINDOW_SECONDS - now)
    token = uuid4().hex
    link.snapshot = {**link.snapshot, "compat_base64": {**state, "lease": token, "lease_until": now + BASE64_LEASE_SECONDS}}
    link.save(update_fields=["snapshot"])
    return token


@django_db_connection
@transaction.atomic
def _release_conversion(caller, task_id, token, converted):
    link = OpenGeneration.objects.select_for_update().get(application_id=caller.app_id, **{tasks.NUMBER_LOOKUP: task_id})
    state = dict(link.snapshot.get("compat_base64", {}))
    if state.get("lease") != token:
        return
    state.pop("lease", None)
    state.pop("lease_until", None)
    if converted:
        now = timezone.now().timestamp()
        if not state.get("count") or now - state.get("window_started", 0) >= BASE64_WINDOW_SECONDS:
            state.update(window_started=now, count=0)
        state["count"] += 1
    link.snapshot = {**link.snapshot, "compat_base64": state}
    link.save(update_fields=["snapshot"])


async def _finish_critical(awaitable):
    """Obtain resources/cleanup results even if the client cancels the request."""
    operation = asyncio.ensure_future(awaitable)
    cancelled = False
    while True:
        try:
            return await asyncio.shield(operation), cancelled
        except asyncio.CancelledError:
            if operation.cancelled():
                raise
            cancelled = True


async def _encode_output(caller, task_id, file_id, remaining):
    response = None
    try:
        response, cancelled = await _finish_critical(run_in_threadpool(_download, caller, task_id, file_id))
        if cancelled:
            raise asyncio.CancelledError()
        expected = int(response.headers.get("Content-Length", "0"))
        if not 0 < expected <= min(MAX_BASE64_FILE_BYTES, remaining):
            return None
        content = bytearray()
        async for chunk in response.body_iterator:
            if len(content) + len(chunk) > expected:
                return None
            content.extend(chunk)
        if len(content) != expected:
            return None
        return base64.b64encode(content).decode("ascii"), expected
    except Exception:
        return None
    finally:
        if response is not None:
            cancelled = False
            close = getattr(response.body_iterator, "aclose", None)
            if close is not None:
                try:
                    _, interrupted = await _finish_critical(close())
                    cancelled |= interrupted
                except Exception:
                    pass
            if response.background is not None:
                try:
                    _, interrupted = await _finish_critical(response.background())
                    cancelled |= interrupted
                except Exception:
                    pass
            if cancelled:
                raise asyncio.CancelledError()


async def prediction(caller, task, options, server, *, count_conversion=True, sync_timed_out=False, prefix=PREFIX):
    urls = []
    for output in task["outputs"]:
        token = media_ticket(caller, task["task_id"], output["file_id"])
        urls.append(f"{server}{prefix}/media/{task['task_id']}/{output['file_id']}?token={token}")
    converted = False
    conversion_complete = False
    lease = None
    encoded_slots = False
    descriptor = None
    finished_at = task.get("finished_at")
    eligible = (options.get("enable_base64_output") and task["status"] == "succeeded" and finished_at is not None
                and timezone.now() - finished_at <= timedelta(hours=24))
    try:
        if eligible:
            encoded_slots = _encoding_slots.acquire(blocking=False)
            if not encoded_slots:
                raise _throttled(1)
            descriptor = _container_slot()
            lease, cancelled = await _finish_critical(run_in_threadpool(_claim_conversion, caller, task["task_id"], count_conversion))
            if cancelled:
                raise asyncio.CancelledError()
            remaining = MAX_BASE64_TOTAL_BYTES
            deadline = time.monotonic() + 25
            for index, output in enumerate(task["outputs"]):
                if deadline <= time.monotonic() or remaining <= 0:
                    break
                try:
                    encoded = await asyncio.wait_for(_encode_output(caller, task["task_id"], output["file_id"], remaining),
                        timeout=min(10, deadline - time.monotonic()))
                except TimeoutError:
                    encoded = None
                if encoded is not None:
                    urls[index], length = encoded
                    remaining -= length
                    converted = True
            conversion_complete = True
    finally:
        try:
            if lease is not None:
                _, cancelled = await _finish_critical(run_in_threadpool(_release_conversion, caller, task["task_id"], lease,
                    converted and conversion_complete and count_conversion))
                if cancelled:
                    raise asyncio.CancelledError()
        finally:
            if encoded_slots:
                _encoding_slots.release()
            if descriptor is not None:
                os.close(descriptor)
    result = {"id": task["task_id"], "model": alias(task["model"]), "status": STATUS[task["status"]],
        "created_at": task["created_at"], "outputs": urls,
        "urls": {"get": f"{server}{prefix}/predictions/{task['task_id']}/result"},
        "quoted_points": task["quoted_points"], "charged_points": task["charged_points"]}
    result["reconciliation_required"] = task.get("reconciliation_required", False)
    result["reconciliation_manual_required"] = task.get("reconciliation_manual_required", False)
    if task.get("billing") is not None:
        result["billing"] = deepcopy(task["billing"])
    # Preserve the media URL array expected by existing WaveSpeed clients. Text,
    # embeddings and rerank output are delivered through an additive typed field.
    if task.get("text_outputs"):
        result["text_outputs"] = deepcopy(task["text_outputs"])
    if task.get("error"):
        result["error"] = task["error"]["message"]
    if sync_timed_out:
        result["code"] = 5004
    return result
