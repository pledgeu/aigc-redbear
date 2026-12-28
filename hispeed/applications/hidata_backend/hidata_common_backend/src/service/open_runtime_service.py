"""Trusted supplier catalog, live original-price quotes and durable execution."""
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import re
import time
from typing import TypedDict
from uuid import uuid4

from django.db import IntegrityError, transaction

from ..config.aiend_client import aiend_client, AiendClientError
from ..model.open_media_connection_model import OpenMediaConnection
from ..model.open_platform_model import OpenModelPublication
from ..model.ai_model import AiModel, AiProvider
from ..utils.exception import BusinessException
from applications.hidata_backend.shared.providers.open_runtime_protocol import PROTOCOL, compile_card, runtime_payload
from applications.hidata_backend.shared.providers.open_media_protocol import TERMINAL_FAILURE_CODE
from applications.hidata_backend.shared.providers.token6688 import Token6688Error

# Confirmed by this supplier's API contract and free dry-run: this website-only
# card returns model_not_available_for_api_key, despite appearing in /v1/models.
API_UNAVAILABLE = {"voice-design": "供应商明确不向 API Key 开放音色设计（免费参数检查返回 model_not_available_for_api_key）"}


@lru_cache(maxsize=512)
def runtime_connection(connection_id):
    if not connection_id:
        return None
    row = OpenMediaConnection.objects.filter(pk=connection_id).first()
    return row if row and row.protocol == PROTOCOL else None


def public_supplier(connection):
    if not connection:
        return None
    # Retain the legacy media-category marker used by existing clients, without
    # publishing the connection identity, routing channels or merchant pricing.
    return {"category": connection.catalog["category"]}


def input_access(record, connection):
    """Local files stay private; transfer owned material to this supplier over TLS.

    Cloud deployments retain their existing expiring OSS signature. Uploading a
    reference file is not an inference request and cannot double-submit a task.
    """
    from . import open_local_storage as local
    from .open_media_connection_service import snapshot
    if not (local.enabled() and record.storage_type == "local" and (record.metadata or {}).get("hispeed_local")):
        from .showcase_storage import ShowcaseStorage
        return ShowcaseStorage.build_access_url(record.storage_path, public_endpoint=True)
    if not connection or not record.storage_path.startswith(f"hidata_ai/users/{record.user_id}/"):
        raise BusinessException("本地素材仅支持已发布的 HiSpeed 供应商模型", 422)
    if record.file_size > 50 * 1024 * 1024:
        raise BusinessException("供应商文件接口单文件不超过 50 MiB", 413)
    # Cache by credential + host; immutable revisions share the same account.
    identity = hashlib.sha256((connection.base_url + connection.catalog["key_fingerprint"]).encode()).hexdigest()
    cached = (record.metadata or {}).get("hispeed_supplier_inputs", {}).get(identity, {})
    if cached.get("created_at", 0) > time.time() - 600:
        return cached["url"]
    try:
        with local._path(record.storage_path).open("rb") as stream:
            result = aiend_client.open_media_upload(snapshot(connection), stream, record.file_name, record.mime_type)
    except (AiendClientError, OSError) as error:
        raise BusinessException("供应商参考素材上传失败，请检查文件权限与格式", 503) from error
    from ..model.files_model import File
    with transaction.atomic():
        current = File.objects.select_for_update().get(pk=record.pk, user_id=record.user_id)
        metadata = dict(current.metadata or {})
        uploads = dict(metadata.get("hispeed_supplier_inputs", {}))
        uploads[identity] = {"url": result["url"], "created_at": time.time()}
        metadata["hispeed_supplier_inputs"] = uploads
        current.metadata = metadata
        current.save(update_fields=["metadata"])
    return result["url"]


def quoted_config(connection, config, params, inputs, prompt, usd_cny_rate):
    from applications.hidata_backend.shared.providers.open_runtime_limits import validate_durations
    from .open_media_connection_service import snapshot
    try:
        validate_durations(connection.catalog, params, inputs)
    except ValueError as error:
        raise BusinessException(str(error), 422) from error
    body = runtime_payload(connection.catalog, connection.upstream_model, prompt, params, inputs)
    try:
        quoted = aiend_client.open_media("estimate", {"connection": snapshot(connection), "payload": body})
        from applications.hidata_backend.shared.providers.token6688 import amount
        if not isinstance(quoted, dict) or "effective_total_rmb" not in quoted:
            raise ValueError()
        estimate = amount(quoted["effective_total_rmb"])
        # Inspect every supplied amount: an invalid ceiling must never be hidden
        # by another usable field, and a lower ceiling cannot erase the estimate.
        reserve = max([estimate] + [amount(quoted[field]) for field in
            ("required_freeze_rmb", "max_effective_total_rmb") if field in quoted])
        if reserve <= 0:
            raise ValueError()
    except (AiendClientError, ValueError, Token6688Error) as error:
        raise BusinessException("供应商未返回有效实时原价，请检查参数或模型线路", 503) from error
    result = deepcopy(config)
    result.update(currency="CNY", cost_basis="effective",
        quote_rule={"strategy": "provider_quote", "quote_amount_cny": str(reserve), "usd_cny_rate": str(usd_cny_rate)},
        settlement_rule={"strategy": "provider_quote", "usd_cny_rate": str(usd_cny_rate)},
        provider_price_snapshot={"mode": "supplier_original", "supplier_estimate_cny": str(estimate),
            "reserved_cost_cny": str(reserve), "source": quoted.get("source", "/v1/pricing-estimate")})
    return result


def validate_voice_access(caller, connection, parameters):
    voice = parameters.get("voice", "")
    if not connection or not isinstance(voice, str) or not voice.startswith("omfvc_"):
        return
    from .open_generation_reads import scoped
    from ..model.generation_model import GenerateTaskOutput
    owned_tasks = scoped(caller).filter(task__status="success").values("task_id")
    for content in GenerateTaskOutput.objects.filter(task_id__in=owned_tasks, output_type="text").values_list("content", flat=True):
        try:
            decoded = json.loads(content)
            if isinstance(decoded, dict) and decoded.get("voice_id") == voice:
                return
        except (ValueError, TypeError):
            pass
    raise BusinessException("声音资产不存在或不属于当前应用", 404)


def advance(task, connection, *, saved, persist):
    from .open_media_connection_service import snapshot
    from .provider_job_lifecycle import advance_provider_job, advance_synchronous_result
    category = connection.catalog.get('category')
    streaming_chat = category == 'chat' and bool(task.params.get('messages'))

    def call(job):
        if streaming_chat:
            from .open_chat_execution import consume
            return consume(task, connection)
        body = {}
        if job["action"] == "submit":
            inputs = deepcopy(task.input_files or [])
            from .showcase_storage import ShowcaseStorage
            for item in inputs:
                key = item.get("private_open_object_key") or ""
                if not key.startswith(f"hidata_ai/users/{task.user_id}/"):
                    raise AiendClientError("素材未授权", "OPEN_RUNTIME_INPUT", 422, submission_rejected=True)
                if item.get("hispeed_local"):
                    from ..model.files_model import File
                    record = File.objects.filter(pk=item["id"], user_id=task.user_id, storage_path=key).first()
                    if record is None:
                        raise AiendClientError("素材不存在", "OPEN_RUNTIME_INPUT", 422, submission_rejected=True)
                    item["public_url"] = input_access(record, connection)
                else:
                    item["public_url"] = ShowcaseStorage.build_access_url(key, public_endpoint=True)
            body = runtime_payload(connection.catalog, connection.upstream_model, task.prompt, task.params, inputs, task.task_id)
            # Namespace user-created voice assets to their owning application.
            if connection.upstream_model in {"voice-clone", "voice-design"}:
                app = ((task.result_summary or {}).get("_provider_job", {}).get("route", {}).get("open_application_id") or "").replace('-', '')
                voice = body["params"].get("voice_id", "")
                body["params"]["voice_id"] = "hs_" + app[:12] + "_" + hashlib.sha256(str(voice).encode()).hexdigest()[:24]
        return aiend_client.open_media("job", {"connection": snapshot(connection), "action": job["action"],
            "provider_task_id": job["provider_task_id"], "provider_state": job.get("provider_state", {}),
            "client_request_id": task.task_id, "payload": body})

    if streaming_chat or category in {"embedding", "rerank"}:
        # This ID names a local receipt, not a queryable upstream job. Persist
        # it with the result so a crash cannot strand it in the polling queue.
        identifier = "sync-" + task.task_id

        def receipt():
            reply = call({"action": "submit", "provider_task_id": ""})
            if (not isinstance(reply, dict) or reply.get("state") != "completed"
                    or reply.get("provider_task_id") != identifier or not isinstance(reply.get("result"), dict)
                    or reply["result"].get("provider_task_id") not in (None, identifier)):
                raise AiendClientError("同步执行回执待核实", "OPEN_RUNTIME_RECEIPT", 502)
            return reply["result"]

        return advance_synchronous_result(saved=saved, call=receipt, persist=persist, checkpoint_id=identifier)

    return advance_provider_job(family=connection.catalog["kind"], model="open_media_v1/" + task.model.code,
        payload={}, saved=saved, call=call, persist=persist, terminal_failure_code=TERMINAL_FAILURE_CODE)


def _supplier_matches(connection, base_url, key_hash):
    return bool(connection and connection.protocol == PROTOCOL
        and connection.base_url.rstrip('/') == base_url.rstrip('/')
        and connection.catalog.get("key_fingerprint") == key_hash)


def _auto_disabled(row):
    state = row.supplier_sync_state or {}
    return state.get("auto_disabled") is True and state.get("connection_id") == str(row.open_media_connection_id)


def read_supplier_catalog(*, base_url, api_key):
    from cryptography.fernet import Fernet
    from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot
    import os
    if not isinstance(api_key, str) or not api_key.isascii() or not api_key.isprintable() or not 1 <= len(api_key.strip()) <= 4096:
        raise BusinessException("供应商密钥格式无效", 422)
    api_key = api_key.strip()
    try:
        encrypted = Fernet(os.environ["HIDATA_OPEN_MEDIA_MASTER_KEY"].encode()).encrypt(api_key.encode()).decode()
    except (KeyError, ValueError, UnicodeError):
        raise BusinessException("未配置有效的供应商连接加密主密钥", 503) from None
    try:
        transport = MediaConnectionSnapshot(base_url=base_url, upstream_model="music", task_type="text_to_audio",
            protocol="token6688_v1", encrypted_key=encrypted)
        base_url = transport.base_url
    except ValueError:
        raise BusinessException("供应商连接地址无效", 422) from None
    try:
        bundle = aiend_client.open_media("catalog", {"connection": {**transport.model_dump(mode="json"), "encrypted_key": encrypted}})
        if not isinstance(bundle, dict) or any(not isinstance(bundle.get(field), list)
                for field in ("models", "cards", "logical", "pricing")):
            raise ValueError()
        allowed = {m["id"]: m for m in bundle["models"] if isinstance(m, dict) and isinstance(m.get("id"), str)}
        if len(allowed) != len(bundle["models"]):
            raise ValueError()
        cards = {m["name"]: m for m in bundle["cards"] if isinstance(m, dict) and isinstance(m.get("name"), str)}
        logical = {m["id"]: m for m in bundle["logical"] if isinstance(m, dict) and isinstance(m.get("id"), str)}
        prices = {m["name"]: m for m in bundle["pricing"] if isinstance(m, dict) and isinstance(m.get("name"), str)}
    except (AiendClientError, KeyError, TypeError, ValueError):
        raise BusinessException("无法读取完整供应商目录，请检查地址、凭据及目录格式", 503) from None
    return base_url, bundle


class CatalogImportResult(TypedDict):
    discovered: int
    published: list[str]
    unchanged: list[str]
    blocked: list[dict[str, str]]
    disabled: list[str]
    removed: list[str]
    restored: list[str]
    removal_sync: bool


def import_catalog(*, base_url, api_key, label="testALL", prefix="", sync_removed=True):
    """Synchronize one supplier account and namespace without changing other routes.

    The external catalog is compiled before locking. Per-model invalid contracts
    and name conflicts are reported independently; a database failure rolls back
    that model's savepoint. Connections and accepted execution snapshots stay
    immutable. Only importer-disabled publications can recover automatically.
    """
    from .open_media_connection_service import create
    from .open_publication_contract import validate_input_schema
    from . import open_publication_version_service as versions
    if not isinstance(prefix, str) or not re.fullmatch(r"[a-z0-9._-]{0,30}", prefix):
        raise BusinessException("公开模型名前缀格式无效", 422)
    api_key = api_key.strip()
    base_url, bundle = read_supplier_catalog(base_url=base_url, api_key=api_key)
    allowed = {m["id"]: m for m in bundle["models"]}
    cards = {m["name"]: m for m in bundle["cards"] if isinstance(m, dict) and isinstance(m.get("name"), str)}
    logical = {m["id"]: m for m in bundle["logical"] if isinstance(m, dict) and isinstance(m.get("id"), str)}
    prices = {m["name"]: m for m in bundle["pricing"] if isinstance(m, dict) and isinstance(m.get("name"), str)}
    # Older AIEND versions return a full snapshot without this optional marker.
    complete = bundle.get("complete", True) is True
    prepared, blocked = [], []
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    for name in sorted(allowed):
        if name in API_UNAVAILABLE:
            blocked.append({"model": name, "reason": API_UNAVAILABLE[name], "code": "api_unavailable"}); continue
        if name not in cards or name not in prices:
            blocked.append({"model": name, "reason": "供应商目录缺少能力卡或可用价格", "code": "missing_contract"}); continue
        public_id = prefix + name
        try:
            if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", public_id):
                raise ValueError("公开模型名格式无效，请配置有效前缀并检查长度")
            card = {**cards[name], **logical.get(name, {}), "id": name}
            compiled = compile_card(card, prices[name])
            compiled.update(supplier_label=label, key_fingerprint=key_hash)
            schema = validate_input_schema(compiled["input_schema"], {}, compiled["defaults"], compiled["task_type"])
            prepared.append((public_id, compiled, schema))
        except (ValueError, TypeError, KeyError, AttributeError):
            # Supplier fields may contain secrets/URLs. Never echo raw exceptions.
            blocked.append({"model": name, "reason": "供应商模型参数、默认值或名称格式无效，请检查能力卡", "code": "invalid_contract"})
    result: CatalogImportResult = {"discovered": len(allowed), "published": [], "unchanged": [], "blocked": blocked,
              "disabled": [], "removed": [], "restored": [], "removal_sync": bool(sync_removed and complete)}
    with transaction.atomic():
        provider, _ = AiProvider.objects.get_or_create(code="open_media_v1",
            defaults={"name": "HiSpeed 供应商连接", "provider_type": "mixed"})
        # Serialize supplier imports before locks/inserts on the global public IDs.
        provider = AiProvider.objects.select_for_update().get(pk=provider.pk)
        if provider.status != 1:
            raise BusinessException("供应商连接服务商已停用，请先在后台启用后重新导入", 409)
        rows = list(OpenModelPublication.objects.select_related("model").select_for_update(of=("self",))
                    .filter(open_media_connection_id__isnull=False).order_by("public_id"))
        connections = OpenMediaConnection.objects.in_bulk([row.open_media_connection_id for row in rows])
        owned = {row.public_id: row for row in rows
            if _supplier_matches(connections.get(row.open_media_connection_id), base_url, key_hash)
            and row.public_id == prefix + connections[row.open_media_connection_id].upstream_model}
        def disable(row, reason):
            # Respect a deliberate manual disable; never convert it into an auto
            # disable that a future sync is allowed to undo.
            if row.enabled or _auto_disabled(row):
                row.enabled = False
                row.supplier_sync_state = {"auto_disabled": True, "connection_id": str(row.open_media_connection_id), "reason": reason}
                row.save(update_fields=["enabled", "supplier_sync_state", "updated_at"])
            result["disabled"].append(row.public_id)
        for blocked_model in blocked:
            row = owned.get(prefix + blocked_model["model"])
            if row and (complete or blocked_model["code"] != "missing_contract"):
                disable(row, blocked_model["code"])
        if result["removal_sync"]:
            for public_id, row in owned.items():
                if connections[row.open_media_connection_id].upstream_model not in allowed:
                    disable(row, "supplier_removed")
                    result["removed"].append(public_id)
        for public_id, compiled, schema in prepared:
            try:
                with transaction.atomic():
                    row = OpenModelPublication.objects.select_related("model").select_for_update(of=("self",)).filter(public_id=public_id).first()
                    old = OpenMediaConnection.objects.filter(pk=row.open_media_connection_id).first() if row else None
                    if row and (old is None or not _supplier_matches(old, base_url, key_hash) or old.upstream_model != compiled["name"]):
                        result["blocked"].append({"model": compiled["name"], "public_id": public_id,
                            "reason": "公开模型名已属于其他来源或账号，请配置不同前缀；原来源保持不变", "code": "source_conflict"})
                        continue
                    if row and old is not None and (not old.enabled or row.model.status != 1):
                        result["disabled"].append(public_id)
                        result["blocked"].append({"model": compiled["name"], "reason": "模型或连接已由管理员停用，导入不会自动启用", "code": "administratively_disabled"})
                        continue
                    recover = bool(row and not row.enabled and _auto_disabled(row))
                    enabled = row.enabled or recover if row else True
                    if old and old.catalog == compiled:
                        if recover:
                            row.enabled = True
                            row.supplier_sync_state = {}
                            row.save(update_fields=["enabled", "supplier_sync_state", "updated_at"])
                            result["restored"].append(public_id)
                        elif not row.enabled:
                            result["disabled"].append(public_id)
                        else:
                            result["unchanged"].append(public_id)
                        continue
                    connection = create(label=(label + " · " + compiled["name"])[:120], protocol=PROTOCOL,
                        task_type=compiled["task_type"], base_url=base_url, upstream_model=compiled["name"],
                        parameter_map=compiled["parameter_map"], prompt_field=compiled["prompt_field"], api_key=api_key, catalog=compiled)
                    config = {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
                        "quote_rule": {"strategy": "provider_quote"}, "settlement_rule": {"strategy": "provider_quote"},
                        "provider_price_source": base_url.rstrip('/') + "/v1/pricing-estimate", "provider_price_version": "supplier-original-v1"}
                    model = AiModel.objects.create(code="openmedia-" + uuid4().hex, name=compiled["display_name"][:100], provider=provider,
                        model_type=compiled["kind"], input_types=["text", "image", "audio", "video"], output_types=[compiled["kind"]],
                        default_params={}, pricing_config=config)
                    values = dict(model=model, task_type=compiled["task_type"], display_name=compiled["display_name"][:100],
                        description=compiled["description"], defaults=compiled["defaults"], parameters=schema["properties"],
                        input_schema=schema, open_media_connection_id=connection.id, open_image_connection_id=None)
                    if row:
                        temporary = OpenModelPublication(**values)
                        updated = versions.preserve_retail_price(versions.snapshot(temporary), versions.active_snapshot(row))
                        revision = versions.append(row, updated); versions.apply(row, revision)
                        row.enabled, row.supplier_sync_state = enabled, {}
                        row.save(update_fields=["enabled", "supplier_sync_state", "updated_at"])
                    else:
                        row = OpenModelPublication.objects.create(public_id=public_id, enabled=True, **values)
                        versions.record_initial(row)
                    if enabled:
                        result["published"].append(public_id)
                        if recover: result["restored"].append(public_id)
                    else:
                        result["disabled"].append(public_id)
            except (BusinessException, ValueError, IntegrityError):
                result["blocked"].append({"model": compiled["name"], "public_id": public_id,
                    "reason": "此模型连接或发布配置无效，请检查能力卡和公开名称后重试", "code": "publication_failed"})
    runtime_connection.cache_clear()
    return result
