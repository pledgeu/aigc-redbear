"""Explicit administrator rotation of one supplier account's published routes.

Ordinary import cannot take over another credential. A short-lived signed plan
binds the reviewed publications, old connections, versions and new credential
digest. The credential itself is never included in the plan or response.
"""
from copy import deepcopy
import hashlib
import json
from uuid import uuid4

from django.core import signing
from django.db import transaction

from ..config.settings import settings
from ..model.ai_model import AiProvider
from ..model.open_media_connection_model import OpenMediaConnection
from ..model.open_platform_model import OpenModelPublication
from ..utils.exception import BusinessException
from . import open_publication_version_service as versions
from . import open_runtime_service as runtime
from .open_media_connection_service import create as create_connection
from .open_publication_contract import validate_input_schema
from applications.hidata_backend.shared.providers.open_runtime_protocol import PROTOCOL, compile_card

SALT = "hispeed.supplier-rotation.v1"
TTL_SECONDS = 600
CONTRACT_FIELDS = ("name", "category", "kind", "task_type", "prompt_field", "parameter_map", "defaults",
                   "input_schema", "file_inputs", "pricing", "max_prompt_chars")


def _key():
    value = settings.GENERATION_QUOTE_SECRET
    if not value or len(value) < 32:
        raise BusinessException("轮换预览签名服务尚未配置", 503)
    return value


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _source(connection_id):
    connection = OpenMediaConnection.objects.filter(pk=connection_id, protocol=PROTOCOL).first()
    if not connection or not connection.catalog.get("key_fingerprint"):
        raise BusinessException("供应商来源不存在或不支持批量轮换", 404)
    return connection


def _source_rows(source):
    connections = OpenMediaConnection.objects.filter(protocol=PROTOCOL, base_url=source.base_url,
        catalog__key_fingerprint=source.catalog["key_fingerprint"]).values("id")
    return OpenModelPublication.objects.select_related("model__provider").filter(open_media_connection_id__in=connections)


def sources():
    rows = list(OpenModelPublication.objects.filter(open_media_connection_id__isnull=False).order_by("public_id"))
    connections = OpenMediaConnection.objects.filter(protocol=PROTOCOL, pk__in=[row.open_media_connection_id for row in rows]).in_bulk()
    groups = {}
    for row in rows:
        source = connections.get(row.open_media_connection_id)
        if not source or not source.catalog.get("key_fingerprint"):
            continue
        identity = (source.base_url, source.catalog["key_fingerprint"])
        group = groups.setdefault(identity, {"source_connection_id": str(source.id), "base_url": source.base_url,
            "label": source.catalog.get("supplier_label", source.label), "models": []})
        group["models"].append({"public_id": row.public_id, "version": row.active_version, "enabled": row.enabled})
    return {"items": list(groups.values())}


def _stamp(row, connection):
    return {"public_id": row.public_id, "version": row.active_version, "connection_id": str(connection.id),
            "enabled": row.enabled, "connection_enabled": connection.enabled,
            "snapshot_digest": _digest(versions.active_snapshot(row)), "sync_digest": _digest(row.supplier_sync_state)}


def _new_contracts(base_url, api_key):
    base_url, bundle = runtime.read_supplier_catalog(base_url=base_url, api_key=api_key)
    if bundle.get("complete", True) is not True:
        raise BusinessException("供应商目录尚不完整，请待完整目录恢复后重新预览轮换", 409)
    cards = {row["name"]: row for row in bundle["cards"] if isinstance(row, dict) and isinstance(row.get("name"), str)}
    logical = {row["id"]: row for row in bundle["logical"] if isinstance(row, dict) and isinstance(row.get("id"), str)}
    prices = {row["name"]: row for row in bundle["pricing"] if isinstance(row, dict) and isinstance(row.get("name"), str)}
    return base_url, bundle, cards, logical, prices


def _review(rows, connections, fetched):
    base_url, bundle, cards, logical, prices = fetched
    allowed = {row["id"] for row in bundle["models"]}
    entries = []
    for row in rows:
        connection = connections[row.open_media_connection_id]
        name = connection.upstream_model
        reason = None
        if name in runtime.API_UNAVAILABLE or name not in allowed or name not in cards or name not in prices:
            reason = "新凭据缺少此模型的完整能力或价格，请调整范围或恢复供应商可用性"
        else:
            try:
                compiled = compile_card({**cards[name], **logical.get(name, {}), "id": name}, prices[name])
                validate_input_schema(compiled["input_schema"], {}, compiled["defaults"], compiled["task_type"])
                if any(compiled.get(field) != connection.catalog.get(field) for field in CONTRACT_FIELDS):
                    reason = "新来源的参数、素材或价格契约发生变化，请先按模型发布新版本"
            except (ValueError, TypeError, KeyError):
                reason = "新凭据返回的模型契约无效"
        entries.append({"public_id": row.public_id, "upstream_model": name, "version": row.active_version,
            "enabled": row.enabled, "connection_enabled": connection.enabled, "eligible": reason is None, "reason": reason})
    return entries


def preview(*, source_connection_id, base_url, api_key, public_ids=None):
    source = _source(source_connection_id)
    if not AiProvider.objects.filter(code="open_media_v1", status=1).exists():
        raise BusinessException("供应商连接服务商已停用", 409)
    query = _source_rows(source)
    if public_ids is not None:
        if not public_ids or len(set(public_ids)) != len(public_ids):
            raise BusinessException("请选择不重复的轮换模型", 422)
        query = query.filter(public_id__in=public_ids)
    rows = list(query.order_by("public_id"))
    if not rows or len(rows) > 500 or (public_ids is not None and len(rows) != len(public_ids)):
        raise BusinessException("轮换范围无效，模型须属于所选供应商来源且最多 500 个", 409)
    connections = OpenMediaConnection.objects.in_bulk([row.open_media_connection_id for row in rows])
    fetched = _new_contracts(base_url, api_key)
    entries = _review(rows, connections, fetched)
    response = {"source_connection_id": str(source.id), "source_url": source.base_url, "target_url": fetched[0],
                "models": entries, "ready": all(entry["eligible"] for entry in entries), "expires_in": TTL_SECONDS,
                "preview_token": None}
    if response["ready"]:
        plan = {"operation_id": uuid4().hex, "source_connection_id": str(source.id), "target_url": fetched[0],
                "new_fingerprint": hashlib.sha256(api_key.strip().encode()).hexdigest(),
                "rows": [_stamp(row, connections[row.open_media_connection_id]) for row in rows]}
        response["preview_token"] = signing.dumps(plan, key=_key(), salt=SALT, compress=True)
    return response


def apply(*, preview_token, api_key, confirmed):
    if confirmed is not True:
        raise BusinessException("请先确认新凭据归属和预览的模型范围", 422)
    try:
        plan = signing.loads(preview_token, key=_key(), salt=SALT, max_age=TTL_SECONDS)
    except signing.SignatureExpired:
        raise BusinessException("轮换预览已过期，请重新预览", 409) from None
    except (signing.BadSignature, ValueError, TypeError):
        raise BusinessException("轮换预览无效，请重新预览", 422) from None
    if (not isinstance(api_key, str) or not api_key.isascii() or not api_key.isprintable()
            or not 1 <= len(api_key.strip()) <= 4096
            or hashlib.sha256(api_key.strip().encode()).hexdigest() != plan["new_fingerprint"]):
        raise BusinessException("新凭据与预览不一致，请重新预览", 409)
    names = [item["public_id"] for item in plan["rows"]]
    with transaction.atomic():
        provider = AiProvider.objects.select_for_update().filter(code="open_media_v1", status=1).first()
        if provider is None:
            raise BusinessException("供应商连接服务商已停用", 409)
        rows = list(OpenModelPublication.objects.select_related("model__provider").select_for_update(of=("self",))
                    .filter(public_id__in=names).order_by("public_id"))
        if len(rows) != len(names):
            raise BusinessException("模型范围已变化，请重新预览", 409)
        current = [versions.active_snapshot(row) for row in rows]
        if all(snapshot.get("supplier_rotation_id") == plan["operation_id"] for snapshot in current):
            return {"operation_id": plan["operation_id"], "rotated": [{"public_id": row.public_id, "version": row.active_version} for row in rows], "replayed": True}
        connections = OpenMediaConnection.objects.select_for_update().order_by("pk").in_bulk([row.open_media_connection_id for row in rows])
        if any(not connections.get(row.open_media_connection_id) for row in rows) or [
            _stamp(row, connections[row.open_media_connection_id]) for row in rows] != plan["rows"]:
            raise BusinessException("来源、模型版本或启停状态已变化，请重新预览", 409)
    # Recheck the target contract outside DB locks. The final transaction rechecks
    # the stamps, so concurrent manual changes cannot be overwritten.
    fetched = _new_contracts(plan["target_url"], api_key)
    if any(not item["eligible"] for item in _review(rows, connections, fetched)):
        raise BusinessException("供应商契约在预览后发生变化，请重新预览", 409)
    with transaction.atomic():
        provider = AiProvider.objects.select_for_update().filter(code="open_media_v1", status=1).first()
        if provider is None:
            raise BusinessException("供应商连接服务商已停用", 409)
        rows = list(OpenModelPublication.objects.select_related("model__provider").select_for_update(of=("self",))
                    .filter(public_id__in=names).order_by("public_id"))
        if len(rows) == len(names) and all(versions.active_snapshot(row).get("supplier_rotation_id") == plan["operation_id"] for row in rows):
            return {"operation_id": plan["operation_id"], "rotated": [{"public_id": row.public_id, "version": row.active_version} for row in rows], "replayed": True}
        connections = OpenMediaConnection.objects.select_for_update().order_by("pk").in_bulk([row.open_media_connection_id for row in rows])
        if len(rows) != len(names) or any(not connections.get(row.open_media_connection_id) for row in rows) or [
            _stamp(row, connections[row.open_media_connection_id]) for row in rows] != plan["rows"]:
            raise BusinessException("模型状态已变化，请重新预览", 409)
        rotated = []
        for row in rows:
            old = connections[row.open_media_connection_id]
            catalog = {**deepcopy(old.catalog), "key_fingerprint": plan["new_fingerprint"]}
            connection = create_connection(label=old.label, base_url=plan["target_url"], api_key=api_key,
                protocol=PROTOCOL, task_type=old.task_type, upstream_model=old.upstream_model,
                prompt_field=old.prompt_field, image_field=old.image_field, parameter_map=old.parameter_map, catalog=catalog)
            if not old.enabled:
                connection.enabled = False
                connection.save(update_fields=["enabled"])
            snapshot = versions.active_snapshot(row)
            snapshot.update(open_media_connection_id=str(connection.id), supplier_rotation_id=plan["operation_id"])
            revision = versions.append(row, snapshot)
            versions.apply(row, revision)
            state = row.supplier_sync_state or {}
            if state.get("auto_disabled") and state.get("connection_id") == str(old.id):
                row.supplier_sync_state = {**state, "connection_id": str(connection.id)}
                row.save(update_fields=["supplier_sync_state"])
            rotated.append({"public_id": row.public_id, "version": revision.version})
    runtime.runtime_connection.cache_clear()
    return {"operation_id": plan["operation_id"], "rotated": rotated, "replayed": False}
