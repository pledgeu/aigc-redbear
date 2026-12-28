"""One upstream step per internal request; accepted jobs are polled by Common."""
import ipaddress
import json
import re
import socket
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as ResolverTimeout
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from threading import BoundedSemaphore, Lock
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers.open_media_protocol import (
    MediaConnectionSnapshot, TERMINAL_FAILURE_CODE, TOKEN6688_MUSIC_FIELDS,
)
from .open_image_controller import service_auth
from .open_chat_controller import ChatStreamRequest, stream as chat_stream
from ..service.open_runtime_job import runtime_job as execute_runtime_job

_resolver = ThreadPoolExecutor(max_workers=4, thread_name_prefix="media-dns")
_slots = BoundedSemaphore(4)


@dataclass
class _ClientEntry:
    client: httpx.Client
    users: int = 0


class MediaClientPool:
    """Bound clients by original TLS host, validated IP and credential identity."""

    def __init__(self, maximum=16):
        self.maximum = maximum
        self._entries = OrderedDict()
        self._lock = Lock()

    @contextmanager
    def lease(self, host, address, token):
        # Separate credentials also isolate any cookies set by the supplier.
        key = (host, address, sha256(token.encode()).digest())
        retired = None
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                idle = None
                if len(self._entries) >= self.maximum:
                    idle = next((item for item, value in self._entries.items() if not value.users), None)
                    if idle is None:
                        raise BusinessException("音视频连接繁忙", 503, submission_rejected=True)
                entry = _ClientEntry(httpx.Client(
                    follow_redirects=False,
                    trust_env=False,
                    timeout=httpx.Timeout(20, connect=5, read=10, pool=5),
                    limits=httpx.Limits(max_connections=4, max_keepalive_connections=2, keepalive_expiry=30),
                ))
                if idle is not None:
                    retired = self._entries.pop(idle).client
                self._entries[key] = entry
            self._entries.move_to_end(key)
            entry.users += 1
        try:
            if retired is not None:
                try:
                    retired.close()
                except Exception:
                    # Retirement must not prevent the new request from running.
                    pass
            yield entry.client
        finally:
            with self._lock:
                entry.users -= 1

    def close(self):
        with self._lock:
            clients = [entry.client for entry in self._entries.values()]
            self._entries.clear()
        for client in clients:
            try:
                client.close()
            except Exception:
                # Continue releasing other clients without exposing transport data.
                pass


_clients = MediaClientPool()


@asynccontextmanager
async def _lifespan(_app):
    try:
        yield
    finally:
        _clients.close()


router = APIRouter(prefix="/internal/open-media", dependencies=[Depends(service_auth)],
                   include_in_schema=False, lifespan=_lifespan)


class ProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection: MediaConnectionSnapshot


class JobRequest(ProbeRequest):
    action: str = Field(pattern=r"^(submit|poll)$")
    provider_task_id: str = Field(default="", max_length=150)
    payload: dict = Field(default_factory=dict)
    provider_state: dict = Field(default_factory=dict, max_length=10)
    client_request_id: str = Field(default="", max_length=128, pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9._:-]{0,127})?$")


def _credential(conn):
    try:
        token = get_env(conn.secret_ref, "") if conn.secret_ref else Fernet(
            get_env("HIDATA_OPEN_MEDIA_MASTER_KEY", "").encode("ascii")
        ).decrypt(conn.encrypted_key.get_secret_value().encode()).decode("ascii")
        if not token or not token.isascii() or not token.isprintable():
            raise ValueError()
        return token
    except (ValueError, InvalidToken, UnicodeError):
        raise BusinessException("音视频连接凭据尚未就绪", 503, submission_rejected=True) from None


def _address(host):
    import os
    if os.getenv("APP_ENV") == "development" and os.getenv("HISPEED_LOCAL_DOH") == "true":
        from applications.shared.public_dns import public_addresses
        try:
            return public_addresses(host)[0]
        except Exception:
            raise BusinessException("供应商公共地址解析不可用", 503, submission_rejected=True) from None
    if not _slots.acquire(blocking=False):
        raise BusinessException("供应商域名解析繁忙", 503, submission_rejected=True)
    try:
        future = _resolver.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    except RuntimeError:
        _slots.release()
        raise BusinessException("供应商域名解析不可用", 503, submission_rejected=True) from None
    future.add_done_callback(lambda _: _slots.release())
    try:
        addresses = [ipaddress.ip_address(row[4][0]) for row in future.result(timeout=3)]
        if not addresses or any(not addr.is_global or addr.is_multicast or addr.is_reserved or
                               (addr.version == 6 and (addr not in ipaddress.IPv6Network("2000::/3") or addr.sixtofour or addr.teredo)) for addr in addresses):
            raise ValueError()
        return str(addresses[0])
    except (OSError, ValueError, ResolverTimeout):
        raise BusinessException("音视频连接地址无法验证", 503, submission_rejected=True) from None


def _request(conn, method, suffix, payload=None, *, files=None, data=None, idempotency_key=None):
    token = _credential(conn)
    target = httpx.URL(conn.base_url + suffix)
    address = _address(target.host)
    started = time.monotonic()
    identity = idempotency_key or ((payload or {}).get("client_request_id") if method == "POST" else None)
    if identity and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", identity):
        raise BusinessException("供应商幂等标识无效", 422, submission_rejected=True)
    try:
        with _clients.lease(target.host, address, token) as client:
            with client.stream(method, target.copy_with(host=address), headers={
                "Host": target.netloc.decode(), "Authorization": "Bearer " + token,
                "Accept": "application/json", **({} if files else {"Content-Type": "application/json"}),
                **({"Idempotency-Key": identity} if identity else {}),
            }, extensions={"sni_hostname": target.host}, **({"files": files, "data": data} if files else {"json": payload} if method == "POST" else {})) as response:
                if (method == "GET" and suffix.startswith(("/v1/tasks/", "/predictions/"))
                        and response.status_code not in {200, 201, 202}):
                    # A failed lookup is not evidence that the accepted paid task
                    # failed. Only a validated terminal task response permits refund.
                    raise BusinessException("供应商任务查询暂不可确认", 502)
                if response.status_code not in {200, 201, 202} and not (conn.protocol.startswith("token6688_") and method == "POST"):
                    rejected = response.status_code in {400, 401, 402, 403, 404, 422, 429}
                    raise BusinessException("音视频供应商拒绝请求" if rejected else "音视频供应商响应暂不可确认",
                                            response.status_code if rejected else 502, submission_rejected=rejected)
                raw = bytearray()
                for part in response.iter_bytes():
                    if len(raw) + len(part) > (16 if suffix == "/models" or conn.protocol.startswith("token6688_") else 1) * 1024 * 1024 or time.monotonic() - started > 20:
                        raise BusinessException("音视频供应商响应超时或过大", 502)
                    raw.extend(part)
        envelope = json.loads(raw)
        if conn.protocol.startswith("token6688_"):
            if not isinstance(envelope, dict):
                raise ValueError()
            data = envelope["data"] if isinstance(envelope.get("data"), dict) else envelope
            accepted = data.get("task_id")
            if method == "POST" and isinstance(accepted, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,150}", accepted):
                return data
            if response.status_code not in {200, 201, 202}:
                rejected = response.status_code in {400, 401, 402, 403, 404, 422, 429}
                # A supplier key may be capped even when its account has funds.
                # Never forward the upstream message, key or account details.
                error = envelope.get("error")
                if (response.status_code == 402 and isinstance(error, dict)
                        and error.get("code") == "api_key_quota_exceeded"):
                    raise BusinessException("供应商调用额度不足", 402, submission_rejected=True,
                                            provider_error={"error_code": "PROVIDER_BALANCE_INSUFFICIENT"})
                raise BusinessException("供应商拒绝请求" if rejected else "供应商响应暂不可确认",
                    response.status_code if rejected else 502, submission_rejected=rejected)
            if envelope.get("code", 200) not in (0, 200, "0", "200"):
                raise ValueError()
            # A bare task receipt can contain its own error message. Pass a
            # confirmed failure to the normal ID-checked settlement path.
            # Lookup errors and ambiguous responses still keep the hold.
            if envelope.get("error") and not (
                conn.protocol == "token6688_runtime_v1" and method == "GET" and data is envelope
                and isinstance(data.get("id"), str) and suffix == "/v1/tasks/" + data["id"]
                and data.get("is_final") is True and data.get("failure_definitive") is True
                and data.get("status") in ("failed", "cancelled", "canceled", "timeout", "deleted")
            ):
                raise ValueError()
            return data
        if not isinstance(envelope, dict) or envelope.get("code") != 200:
            # An HTTP success with an error envelope may still hide an accepted POST.
            raise ValueError()
        return envelope.get("data")
    except (httpx.HTTPError, ValueError, UnicodeError):
        raise BusinessException("音视频供应商响应暂不可确认", 502) from None


@router.post("/probe")
def probe(request: ProbeRequest):
    if request.connection.protocol == "token6688_runtime_v1":
        row = _request(request.connection, "GET", "/v1/skills/models/" + request.connection.upstream_model)
        return success_response(data={"ok": row.get("name") == request.connection.upstream_model,
                                      "model_found": row.get("name") == request.connection.upstream_model})
    if request.connection.protocol == "token6688_v1":
        return _token6688_probe(request.connection)
    rows = _request(request.connection, "GET", "/models")
    if not isinstance(rows, list) or not any(isinstance(row, dict) and
            row.get("model_id", row.get("id")) == request.connection.upstream_model for row in rows):
        raise BusinessException("供应商目录未找到配置的音视频模型", 422)
    row = next(row for row in rows if isinstance(row, dict) and row.get("model_id", row.get("id")) == request.connection.upstream_model)
    expected = request.connection.task_type.replace("_", "-")
    compatible = {expected, "text-to-speech"} if expected == "text-to-audio" else {expected}
    if row.get("type") and row["type"] not in compatible:
        raise BusinessException("供应商模型能力与配置的任务类型不符", 422)
    definition = row.get("api_schema")
    schemas = definition.get("api_schemas", []) if isinstance(definition, dict) else []
    schema = next((entry.get("request_schema") for entry in schemas if isinstance(entry, dict)
                   and entry.get("type") == "model_run" and entry.get("method") == "POST"), None)
    contract = {}
    if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
        contract = {"input_contract": {
            "required": [name for name in schema.get("required", []) if isinstance(name, str)][:100],
            "properties": {name: {key: spec[key] for key in ("type", "enum", "minimum", "maximum") if key in spec}
                           for name, spec in schema["properties"].items() if isinstance(spec, dict)},
        }}
    return success_response(data={"ok": True, "model_found": True, **contract})


@router.post("/job")
def job(request: JobRequest):
    if request.connection.protocol == "token6688_runtime_v1":
        return runtime_job(request, _request)
    conn = request.connection
    if conn.protocol == "token6688_v1":
        return _token6688_job(request)
    if request.action == "poll":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", request.provider_task_id):
            raise BusinessException("供应商任务编号无效", 422)
        data = _request(conn, "GET", f"/predictions/{request.provider_task_id}/result")
    else:
        payload = request.payload
        if not isinstance(payload.get(conn.prompt_field), str) or not payload[conn.prompt_field].strip():
            raise BusinessException("音视频提示词无效", 422, submission_rejected=True)
        allowed = {conn.prompt_field, *conn.parameter_map.values()}
        if conn.task_type == "image_to_video":
            allowed.add(conn.image_field)
            from applications.hidata_backend.shared.providers.open_image_protocol import valid_base_url
            # Input is a fresh signed HTTPS URL; credentials/query are allowed only in its query.
            from urllib.parse import urlsplit
            image = payload.get(conn.image_field)
            try:
                if not isinstance(image, str):
                    raise ValueError()
                parsed = urlsplit(image)
                valid_base_url(f"{parsed.scheme}://{parsed.netloc}")
                if parsed.fragment:
                    raise ValueError()
            except (ValueError, TypeError, AttributeError):
                raise BusinessException("首帧素材地址无效", 422, submission_rejected=True) from None
        if payload.keys() - allowed:
            raise BusinessException("音视频参数映射不符合连接配置", 422, submission_rejected=True)
        data = _request(conn, "POST", "/" + conn.upstream_model, payload)
    if not isinstance(data, dict):
        raise BusinessException("供应商任务响应无效", 502)
    task_id = data.get("id")
    if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_id) or (request.action == "poll" and task_id != request.provider_task_id):
        raise BusinessException("供应商任务身份不匹配", 502)
    if request.action == "submit":
        accepted = {"provider_task_id": task_id, "state": "submitted",
                    "poll_after_seconds": 2 if conn.task_type == "text_to_audio" else 5}
        if data.get("status") == "completed":
            try:
                result = _completed_result(conn, task_id, data.get("outputs"))
            except BusinessException:
                # A malformed optional result cannot discard a confirmed paid ID.
                pass
            else:
                # Common checkpoints this ID before consuming the result.
                accepted.update(state="completed", result=result)
        return success_response(data=accepted)
    state = data.get("status")
    if state in {"failed", "cancelled", "canceled", "timeout", "deleted"}:
        raise BusinessException("供应商音视频任务执行失败", 422,
                                provider_error={"error_code": TERMINAL_FAILURE_CODE})
    result = None
    if state == "completed":
        result = _completed_result(conn, task_id, data.get("outputs"))
    elif state not in {"created", "queued", "pending", "processing"}:
        raise BusinessException("供应商任务状态无法确认", 502)
    return success_response(data={"provider_task_id": task_id, "state": "completed" if result else "processing",
                                  "poll_after_seconds": 2 if conn.task_type == "text_to_audio" else 5,
                                  **({"result": result} if result else {})})


def _completed_result(conn, task_id, outputs):
    from urllib.parse import urlsplit

    if not isinstance(outputs, list) or not 1 <= len(outputs) <= 16:
        raise BusinessException("供应商媒体结果无效", 502)
    for url in outputs:
        try:
            parsed = urlsplit(url) if isinstance(url, str) and len(url) <= 8192 else None
            if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
                raise ValueError()
        except ValueError:
            raise BusinessException("供应商媒体地址无效", 502) from None
    return {"provider_name": "open_media_v1", "provider_task_id": task_id,
            "audios" if conn.task_type == "text_to_audio" else "videos": [{"url": url} for url in outputs]}


def _token6688_probe(conn):
    # Both documented model IDs resolve to the music capability card.
    row = _request(conn, "GET", "/v1/skills/models/music")
    if not isinstance(row, dict) or row.get("name") != "music" or row.get("type") != "audio":
        raise BusinessException("供应商目录未找到音乐生成能力", 422)
    properties = {"prompt": {"type": "string"}}
    for item in row.get("params", []):
        if not isinstance(item, dict) or item.get("name") not in TOKEN6688_MUSIC_FIELDS.values():
            continue
        rule = {"type": "integer" if item["name"] == "duration" else "string"}
        if isinstance(item.get("enum"), list):
            rule["enum"] = item["enum"]
        for source, target in (("min", "minimum"), ("max", "maximum")):
            if type(item.get(source)) in {int, float}:
                rule[target] = item[source]
        properties[item["name"]] = rule
    return success_response(data={"ok": True, "model_found": True,
        "input_contract": {"required": ["prompt"], "properties": properties}})


def _token6688_job(request):
    from applications.hidata_backend.shared.providers.token6688 import Token6688Error, amount
    from applications.hidata_backend.shared.providers.token6688_audio import build_params
    from applications.hidata_aiend.src.provider.token6688.audio import audio_outputs

    conn = request.connection
    if request.action == "submit":
        if request.payload.keys() - {conn.prompt_field, *conn.parameter_map.values()}:
            raise BusinessException("音乐参数映射不符合连接配置", 422, submission_rejected=True)
        public = {source: request.payload[target] for source, target in conn.parameter_map.items() if target in request.payload}
        public["prompt"] = request.payload.get(conn.prompt_field)
        try:
            params = build_params(public)
        except Token6688Error as exc:
            raise BusinessException("音乐输入不符合生成参数要求", 422, submission_rejected=True) from exc
        if "duration" in public:
            duration = public["duration"]
            if type(duration) is not int or not 10 <= duration <= 360:
                raise BusinessException("音乐时长须为 10–360 秒整数", 422, submission_rejected=True)
            params["duration"] = duration
        body = {"model_id": conn.upstream_model, "modality": "audio", "operation": "generate", "params": params,
                "client_request_id": request.client_request_id or "hispeed-" + uuid4().hex}
        if conn.lane_id:
            body["lane_id"] = conn.lane_id
        task = _request(conn, "POST", "/api/v1/model-runtime/invoke", body)
        task_id = task.get("task_id") if isinstance(task, dict) else None
        if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_id):
            raise BusinessException("音乐提交结果待核实，缺少任务编号", 502)
        # Never inspect optional inline output before Common checkpoints acceptance.
        return success_response(data={"provider_task_id": task_id, "state": "submitted", "poll_after_seconds": 5})

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", request.provider_task_id):
        raise BusinessException("供应商任务编号无效", 422)
    task = _request(conn, "GET", "/v1/tasks/" + request.provider_task_id)
    if not isinstance(task, dict) or (task.get("id") or task.get("task_id")) != request.provider_task_id:
        raise BusinessException("音乐任务身份不匹配", 502)
    if task.get("is_final") is not True:
        return success_response(data={"provider_task_id": request.provider_task_id, "state": "processing", "poll_after_seconds": 5})
    if task.get("status") in {"failed", "cancelled", "canceled", "timeout", "deleted"}:
        raise BusinessException("供应商音乐任务执行失败", 422,
                                provider_error={"error_code": TERMINAL_FAILURE_CODE})
    if task.get("status") != "completed" or task.get("error"):
        raise BusinessException("供应商音乐任务终态尚无法确认", 502)
    if task.get("cdn_pending"):
        raise BusinessException("供应商音乐结果正在转存", 502)
    if conn.lane_id and task.get("channel_id") != conn.lane_id:
        raise BusinessException("供应商音乐渠道与配置不匹配", 502)
    try:
        outputs = audio_outputs(task)
        result = _completed_result(conn, request.provider_task_id, [entry["url"] for entry in outputs])
        result["audios"] = outputs
        billing = task.get("billing")
        if not isinstance(billing, dict):
            billing = {}
        if billing.get("actual_cost_credits") is not None:
            result["usage"] = {"provider_cost_cny": str(amount(billing["actual_cost_credits"])),
                               "output_count": len(outputs), "generation_calls": 1}
    except (Token6688Error, ValueError, TypeError):
        raise BusinessException("供应商音乐输出或回执尚未完整", 502) from None
    return success_response(data={"provider_task_id": request.provider_task_id, "state": "completed", "result": result})


def runtime_job(request, call):
    return execute_runtime_job(request, call, resolve=_address, clients=_clients)


@router.post("/chat/stream")
def stream(request: ChatStreamRequest):
    return chat_stream(request, resolve=_address, clients=_clients, credential=_credential)
