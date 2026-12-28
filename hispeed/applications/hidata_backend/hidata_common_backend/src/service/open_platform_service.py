"""HiSpeed applications, API keys and transactional generation submission."""

import hashlib
import json
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from datetime import timedelta
from uuid import UUID, uuid4

from django.db import connection, transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from ..model.generation_model import GenerateTask, GenerateTaskOutput
from ..model.open_platform_model import OpenApiKey, OpenApiKeyBudget, OpenApplication, OpenGeneration
from ..schema.generation_schema import GenerateTaskCreateSchema
from ..schema.open_platform_schema import GenerationRequest, resolve_parameters
from ..utils.exception import BusinessException
from ..utils.inference_metrics import measure
from .generation_service import GenerateService
from .open_platform_errors import OpenError, missing
from .open_protocols import PREFIX, SDK_BASE, flat_collision, supports_generation, supports_edit
from . import open_inference_access as access, open_inference_admission as admission
from . import open_inference_registry as registry
from . import open_generation_reads as reads, open_publications, open_task_contract as tasks
from .billing_read_snapshot import consistent_billing_read
from .model_access_service import select_generation_model
from .open_platform_files import file_rules, require_app_files, validate_file_roles, validate_owned_file_types
from .open_platform_limits import enforce_submission_limits
from .open_publication_contract import resolve_publication_parameters
from .open_platform_timing import REQUEST_STARTED_AT, record_stage
from applications.hidata_backend.shared.providers.open_image_protocol import image_parameters


# Existing routers and Webhook workers also import these read operations.
history = reads.history
STATUSES = reads.STATUSES
_output_files = reads.output_files
_text_outputs = reads.text_outputs
_billing = reads.billing


@dataclass(frozen=True)
class Caller:
    user_id: int
    app_id: UUID
    key_id: UUID | None = None
    family_id: UUID | None = field(default=None, compare=False)
    scope: access.Scope | None = field(default=None, compare=False)
    quota_unavailable: bool = field(default=False, compare=False)

    @property
    def base(self):
        return "/api/open/v1" if self.key_id else f"/api/developers/applications/{self.app_id}"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(secret: str) -> Caller:
    if not secret.startswith("hd_live_") or len(secret) != 51:
        raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    caller, last_used = access.credential(_digest(secret), Caller)
    # Only this informational timestamp is coalesced. Authentication and
    # current scope checks still read the database on every request.
    now = timezone.now()
    cutoff = now - timedelta(seconds=60)
    if last_used is None or last_used <= cutoff:
        active = OpenApiKey.objects.filter(pk=caller.key_id, active=True)
        changed = active.filter(Q(last_used_at__isnull=True) | Q(last_used_at__lte=cutoff)).update(last_used_at=now)
        if not changed and not active.exists():
            raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    return caller


def owned_app(user_id: int, app_id: UUID) -> Caller:
    if not OpenApplication.objects.filter(pk=app_id, owner_id=user_id, owner__status=1).exists():
        raise missing()
    return Caller(user_id, app_id)


def applications(user_id: int):
    return {"items": list(OpenApplication.objects.filter(owner_id=user_id).order_by("created_at")
                          .values("id", "name", "created_at"))}


def create_application(user_id: int, name: str):
    app = OpenApplication.objects.create(owner_id=user_id, name=name)
    return {"id": app.id, "name": app.name, "created_at": app.created_at}


def generation_context(user_id: int, public_task_id: str):
    # Both ORM layouts retain the same public task number. This lets clean
    # history links select an owned application without putting its UUID in URLs.
    row = OpenGeneration.objects.filter(
        application__owner_id=user_id, **{tasks.NUMBER_LOOKUP: public_task_id},
    ).values("application_id").first()
    if not row:
        raise missing()
    return row


KEY_FIELDS = ("id", "name", "prefix", "active", "created_at", "last_used_at")


def _key_info(key, *, budget_usage=None):
    from .open_key_budget import info
    return {**{field: getattr(key, field) for field in KEY_FIELDS}, **info(key, budget_usage)}


@consistent_billing_read
def keys(caller: Caller):
    from .open_key_budget import application_totals
    budgets = application_totals(caller.app_id)
    records = list(OpenApiKey.objects.select_related('budget').filter(application_id=caller.app_id).order_by("-created_at"))
    metrics = {r["key_id"]: r for r in OpenGeneration.objects.filter(application_id=caller.app_id, key_id__isnull=False)
               .values("key_id").annotate(request_count=Count("id"), charged_points=Sum("task__cost_point"))}
    rows = []
    for key in records:
        row = _key_info(key, budget_usage=budgets)
        usage = metrics.get(row["id"], {})
        row.update(request_count=usage.get("request_count", 0), charged_points=usage.get("charged_points") or 0)
        rows.append(row)
    return {"items": rows, "capabilities": {"edit_keys": True, "spend_limits": True, "currency": "CNY"}}


@transaction.atomic
def issue_key(caller: Caller, name: str, spend_limit_cny=None, *, budget=None):
    from .open_key_budget import lock_owner
    lock_owner(caller)
    # 256 random bits. Store only the display prefix and the digest used to authenticate.
    secret = "hd_live_" + secrets.token_urlsafe(32)
    budget = budget or OpenApiKeyBudget.objects.create(application_id=caller.app_id, spend_limit_cny=spend_limit_cny)
    key = OpenApiKey.objects.create(application_id=caller.app_id, name=name, prefix=secret[:16], digest=_digest(secret), budget=budget)
    return {**_key_info(key), "secret": secret}


@transaction.atomic
def change_key(caller: Caller, key_id: UUID, *, rotate: bool):
    from .open_key_budget import lock_owner, ensure_family
    lock_owner(caller)
    key = OpenApiKey.objects.select_for_update(no_key=True).filter(application_id=caller.app_id, pk=key_id).first()
    if not key:
        raise missing()
    if rotate and not key.active:
        raise OpenError(409, "key_revoked", "已停用的密钥不能轮换")
    budget = ensure_family(key) if rotate else None
    key.active = False
    key.save(update_fields=["active"])
    return issue_key(caller, key.name, budget=budget) if rotate else _key_info(key)


@transaction.atomic
def edit_key(caller: Caller, key_id: UUID, changes: dict):
    from .open_key_budget import lock_owner, ensure_family, check_limit, require_bounded_pending_tasks
    lock_owner(caller)
    key = OpenApiKey.objects.select_for_update(no_key=True).prefetch_related('budget').filter(application_id=caller.app_id, pk=key_id).first()
    if key is None:raise missing()
    if not key.active:raise OpenError(409, 'key_revoked', '已撤销的密钥不能编辑')
    if 'spend_limit_cny' in changes:
        budget = ensure_family(key)
        amount = changes['spend_limit_cny']
        if amount is not None:
            require_bounded_pending_tasks(key)
            try:check_limit(key, amount=amount)
            except OpenError as error:
                if error.code == 'key_spend_limit_exceeded':
                    raise OpenError(409, 'key_limit_below_usage', '消费上限不能低于已消费与预留金额之和', details=error.details) from None
                raise
        budget.spend_limit_cny = amount
        budget.save(update_fields=['spend_limit_cny'])
    if 'name' in changes:
        key.name = changes['name'];key.save(update_fields=['name'])
    return _key_info(key)


@contextmanager
def _published_request(publication, *, pin_price=True):
    from ..utils.open_image_context import published_pricing_request, published_parameter_request, published_runtime_request
    from .open_runtime_service import runtime_connection
    from .open_publication_version_service import active_snapshot
    if getattr(publication, "open_media_connection_id", None):
        from ..utils.open_image_context import published_connected_media
        context = published_connected_media(publication.model.code, publication.model.provider.code)
    elif not publication.open_image_connection_id:
        from ..utils.open_image_context import published_media_request
        context = published_media_request(publication.model.code, publication.model.provider.code)
    else:
        from .open_image_connection_service import published_image_request
        context = published_image_request(publication.model.code)
    snapshot = getattr(publication, '_pinned_release', None) or active_snapshot(publication)
    pricing = snapshot["pricing_config"] if pin_price else None
    from ..utils.open_image_context import published_sale_request
    from .open_platform_pricing import multiplier as price_multiplier
    multiplier = price_multiplier(snapshot)
    runtime = getattr(publication, "_pinned_runtime", _UNRESOLVED)
    if runtime is _UNRESOLVED:
        runtime = runtime_connection(publication.open_media_connection_id)
    with context, published_sale_request(multiplier), published_pricing_request(publication.model.code, pricing), published_parameter_request(
        publication.model.code, (publication.input_schema or {}).get("properties", {})
    ), published_runtime_request(publication.model.code, runtime):
        yield


def _usable(publication, user_id):
    if not open_publications.task_compatible(publication):
        return False
    try:
        with _published_request(publication, pin_price=False):
            return select_generation_model(user_id, publication.model.code) is not None
    except BusinessException as exc:
        if exc.status_code in (403, 404, 503):
            return False
        raise


def _publication(user_id, public_id, *, lock=False):
    from .seedance_public import stored_id
    row = open_publications.find(stored_id(public_id), lock=lock)
    if not row or not _usable(row, user_id):
        raise OpenError(404, "model_not_found", "模型未开放或当前账号无权使用")
    return row


_UNRESOLVED = object()


def _model_info(row, *, runtime=_UNRESOLVED):
    from .seedance_public import model_id
    public_id = model_id(row.public_id)
    from .open_runtime_service import runtime_connection, public_supplier
    connection = runtime_connection(row.open_media_connection_id) if runtime is _UNRESOLVED else runtime
    supplier = public_supplier(connection)
    info = {"id": public_id, "name": row.display_name, "description": row.description,
            "parameters": row.input_schema.get("properties", row.parameters),
            "defaults": ({**{name: spec["default"] for name, spec in row.input_schema.get("properties", {}).items() if isinstance(spec, dict) and "default" in spec}, **row.defaults}
                         if row.input_schema else resolve_parameters(row.parameters, row.defaults, {})),
            "input_schema": row.input_schema or {"type": "object", "properties": row.parameters, "additionalProperties": False},
            "model_version": row.active_version,
            "modality": row.model.model_type, "task_type": row.task_type, "file_inputs": file_rules(row, runtime=connection),
            "pricing_unit": "points", "supplier": supplier,
            "published_at": getattr(row, "created_at", None)}
    from applications.hidata_backend.shared.providers.open_chat_protocol import enabled as chat_enabled, schema as chat_schema
    if chat_enabled(connection):
        info['input_schema'] = chat_schema(info['input_schema'])
        info['parameters'] = info['input_schema']['properties']
    media_available = info['modality'] != 'text' or (supplier or {}).get('category') in {'audio', 'chat'}
    info['protocols'] = {
        'native': {'available': media_available, 'base_path': '/api/open/v1',
                   'model': public_id, 'submit_path': '/generations'},
        'openai_images': {'available': supports_generation(info), 'base_path': '/api/open/v1',
                          'model': public_id, 'submit_path': '/images/generations'},
        'openai_chat': {'available': chat_enabled(connection), 'base_path': '/api/open/v1',
                        'model': public_id, 'submit_path': '/chat/completions', 'stream': chat_enabled(connection)},
        'openai_image_edits': {'available': supports_edit(info), 'base_path': '/api/open/v1',
                               'model': public_id, 'submit_path': '/images/edits'},
        'wavespeed': {'available': media_available and not flat_collision(info),
                      'base_path': PREFIX, 'sdk_base_path': SDK_BASE,
                      'model': 'hispeed/' + public_id, 'submit_path': '/hispeed/' + public_id},
    }
    if row.model.code == "dreamkey-seedance-2-5":
        from applications.hidata_backend.shared.providers.dreamkey import PUBLIC_DEFAULTS, WAVE_DEFAULTS, public_protocol
        info.update(name='Seedance 2.5', description='Seedance 2.5 视频生成、全模态参考、编辑、延长、Draft、MOV。')
        info['defaults'] = dict(PUBLIC_DEFAULTS)
        info["protocols"]["wavespeed"]["defaults"] = dict(WAVE_DEFAULTS)
        info["protocols"]["seedance"] = public_protocol()
    open_publications.public_parameter_help(info)
    return info


def models(user_id):
    return {"items": [_model_info(row, runtime=runtime) for row, runtime in open_publications.visible(user_id)]}


def model(user_id, public_id):
    return _model_info(_publication(user_id, public_id))


def caller_models(caller):
    return {"items": [item for item in models(caller.user_id)["items"] if access.allowed(caller, item["id"])]}


def caller_model(caller, public_id):
    access.require_model(caller, public_id)
    return model(caller.user_id, public_id)


def _validate_audio(model, published, prompt):
    params = {**(model.default_params or {}), **published}
    if model.code == "suno-music":
        from applications.hidata_backend.shared.providers import token6688_audio
        try:
            token6688_audio.build_params({**params, "text": prompt})
        except token6688_audio.Token6688Error:
            raise ValueError("歌曲文字、模式或参数组合无效") from None
    if model.code == "doubao-seed-tts-2-0":
        if not str(params.get("speaker") or "").strip():
            raise ValueError("语音合成需要有效的 speaker")
        if params.get("output_format", "mp3") not in {"mp3", "pcm", "ogg", "opus"}:
            raise ValueError("当前音色不支持该输出格式")
        if "sample_rate" in params and params["sample_rate"] not in {8000, 16000, 24000, 48000}:
            raise ValueError("当前音色不支持该采样率")
        for name, lo, hi in (("speed", 0.5, 2), ("volume", 0.5, 2), ("pitch", -12, 12), ("bit_rate", 8000, 512000)):
            if name in params and (type(params[name]) not in {float, int} or not lo <= params[name] <= hi):
                raise ValueError(f"参数 {name} 超出音色允许范围")


@measure("quote", "estimate")
def _prepare(caller, body, *, lock=False, require_chat=False):
    access.require_model(caller, body.model)
    row = _publication(caller.user_id, body.model, lock=lock)
    if lock:
        registry.pin_release(row)
    from .open_runtime_service import runtime_connection, validate_voice_access
    runtime = runtime_connection(row.open_media_connection_id)
    if lock:
        # The selected connection is locked until submission commits. Keep this
        # instance local to the pinned publication, including an absent runtime.
        row._pinned_runtime = runtime
    from applications.hidata_backend.shared.providers.open_chat_protocol import enabled as chat_enabled, schema as chat_schema
    # Protocol eligibility must come from the very publication locked for billing.
    if require_chat and not chat_enabled(runtime):
        raise OpenError(422, "chat_model_required", "请选择已发布的聊天模型", details={"param": "model"})
    if chat_enabled(runtime):
        # This freshly loaded publication is never saved by the request path.
        row.input_schema = chat_schema(row.input_schema)
    # Only configured chat and audio runtimes have a supported paid execution path.
    if row.model.model_type == "text" and not (runtime and runtime.catalog.get("category") in {"audio", "chat"}):
        raise OpenError(422, "text_models_external", "文本模型请前往 https://openhirouter.com 使用；HiSpeed 仅提供图片、视频与音频模型接入",
                        details={"url": "https://openhirouter.com"})
    try:
        if row.model.code == "dreamkey-seedance-2-5":
            from applications.hidata_backend.shared.providers.dreamkey import prompt_options
            prompt, supplied = prompt_options(body.prompt, body.parameters)
            if not prompt:
                raise ValueError("请提供提示词或参考素材")
            body = body.model_copy(update={"prompt": prompt, "parameters": supplied})
        rules = file_rules(row, runtime=runtime)
        validate_file_roles(body.input_files, rules)
        supplied = body.parameters
        if runtime:
            from applications.hidata_backend.shared.providers.open_runtime_protocol import media_parameters
            supplied = media_parameters(runtime.catalog, supplied, body.input_files, row.defaults)
        params = resolve_publication_parameters(row, supplied)
        if row.open_image_connection_id:
            if params.keys() - {"size", "quality"}:
                raise ValueError("此模型仅支持 size 和 quality")
            image_parameters({**(row.model.default_params or {}), **params})
        validate_voice_access(caller, runtime, params)
        if runtime and len(body.prompt) > runtime.catalog["max_prompt_chars"]:
            raise ValueError("提示词超过此模型允许的长度")
        if row.model.code == "dreamkey-seedance-2-5":
            from .dreamkey_service import prepare
            params = prepare(caller, params, body.input_files)
        elif not runtime and row.task_type.endswith("_to_video") and "duration" in params:
            if type(params["duration"]) is not int or not 1 <= params["duration"] <= 60:
                raise ValueError("视频时长需为 1 至 60 整秒")
        if row.task_type == "text_to_audio":
            _validate_audio(row.model, params, body.prompt)
            if row.public_id == "music":
                from .open_music_encoding import requested_mp3
                row._music_mp3 = requested_mp3(runtime, body.parameters, params)
    except ValueError as exc:
        raise OpenError(422, "invalid_parameter", str(exc)) from exc
    require_app_files(caller.user_id, caller.app_id, [item.file_id for item in body.input_files], caller=caller)
    validate_owned_file_types(caller, row, body.input_files, rules)
    request = GenerateTaskCreateSchema(model_code=row.model.code, prompt=body.prompt, task_type=row.task_type,
                                       input_files=[item.model_dump() for item in body.input_files], params=params)
    with _published_request(row):
        quote, prepared = GenerateService._quote_prepared_request(user_id=caller.user_id, request=request)
    return row, request, quote, prepared


def quote(caller, body):
    _, _, receipt, _prepared = _prepare(caller, body)
    return {"quoted_points": receipt.quoted_point, "expires_at": receipt.expires_at}


def _rows(caller):
    return reads.scoped(caller).select_related("task")


def _reserve_generation(caller, body, idempotency_key, fingerprint):
    identity = {"application_id": caller.app_id,
                "idempotency_digest": _digest(idempotency_key or secrets.token_urlsafe(32))}
    defaults = {"key_id": caller.key_id, "source": "api" if caller.key_id else "playground",
                "public_model": body.model, "request_hash": fingerprint}
    if connection.vendor != "postgresql":
        return OpenGeneration.objects.get_or_create(**identity, defaults=defaults)

    # Reserve before quoting, without a pre-read, savepoint or expected unique
    # violation. Only this specific conflict is a replay. A competing transaction
    # that rolls back leaves us free to insert the reservation ourselves.
    table = connection.ops.quote_name(OpenGeneration._meta.db_table)
    fields = {"id": uuid4(), **identity, **defaults, "created_at": timezone.now()}
    with connection.cursor() as cursor:
        cursor.execute(f"""
            INSERT INTO {table} (id, application_id, idempotency_digest, key_id, source,
                                 public_model, request_hash, created_at, snapshot)
            VALUES (%(id)s, %(application_id)s, %(idempotency_digest)s, %(key_id)s, %(source)s,
                    %(public_model)s, %(request_hash)s, %(created_at)s, '{{}}'::jsonb)
            ON CONFLICT (application_id, idempotency_digest) DO NOTHING RETURNING id
        """, fields)
        inserted = cursor.fetchone()
    if inserted:
        values = {**fields, "task_id": None, "snapshot": {}}
        columns = [field.attname for field in OpenGeneration._meta.concrete_fields]
        return OpenGeneration.from_db(connection.alias, columns, [values[name] for name in columns]), True
    # READ COMMITTED needs a fresh statement to see a winner that was still
    # uncommitted when INSERT started. Never update the original link on replay.
    return OpenGeneration.objects.select_related("task").get(**identity), False


@measure("admission", "submit")
@transaction.atomic
def create(caller: Caller, body: GenerationRequest, idempotency_key: str | None, *, request_fingerprint=None, require_chat=False):
    request_received_at = REQUEST_STARTED_AT.get() or timezone.now()
    # The v1 fingerprint predates input_files. An omitted/empty list still replays the original image task.
    payload = body.model_dump(exclude={"input_files"} if not body.input_files else set())
    fingerprint = request_fingerprint or _digest(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    link, new = _reserve_generation(caller, body, idempotency_key, fingerprint)
    if not new:
        if link.request_hash != fingerprint:
            raise OpenError(409, "idempotency_conflict", "同一幂等键已用于不同的请求")
        return reads.one(link, access.bind(caller))

    enforce_submission_limits(caller)
    # Serialize policy edits and key rotation with new work on this owner.
    caller = access.bind(caller)
    access.require_write(caller)
    publication, request, receipt, prepared = _prepare(caller, body, lock=True, require_chat=require_chat)
    if body.max_points is not None and receipt.quoted_point > body.max_points:
        raise OpenError(409, "budget_exceeded", "预计积分超过 max_points")
    release = registry.manifest(publication, _model_info(publication, runtime=publication._pinned_runtime))
    decision = admission.enforce(caller, release, request.params)
    with _published_request(publication):
        task = GenerateService._create_reserved_open_task(caller, link, request, receipt, prepared)
    if body.input_files:
        from ..model.files_model import File
        from ..utils.oss_util import OssUtil
        owned = File.objects.filter(pk__in=[f.file_id for f in body.input_files], user_id=caller.user_id,
                                    status=1).values_list("pk", "storage_path")
        keys = {pk: OssUtil._validate_object_key(key) for pk, key in owned}
        if len(keys) != len(body.input_files) or any(not key.startswith(f"hidata_ai/users/{caller.user_id}/") for key in keys.values()):
            raise missing()
        # A worker obtains a fresh URL only when it submits to the supplier. Never persist signed URLs.
        task.input_files = [{**item, "public_url": None, "private_open_object_key": keys[item["id"]]} for item in task.input_files]
        task.save(update_fields=["input_files"])
    route = task.result_summary["_provider_job"]["route"]
    if (task.model_id != publication.model_id or route["model_code"] != publication.model.code
            or route["provider_code"] != publication.model.provider.code):
        raise OpenError(503, "model_unavailable", "已发布的模型通道暂不可用")
    if publication.open_media_connection_id:
        route["open_media_connection_id"] = str(publication.open_media_connection_id)
        route["open_application_id"] = str(caller.app_id)
        route["open_published_route"] = True
        if getattr(publication, "_music_mp3", None):
            # Keep delivery instructions off the supplier payload, quotes,
            # customer parameters and idempotency fingerprint.
            route["music_mp3"] = publication._music_mp3
    elif publication.open_image_connection_id:
        route["open_image_connection_id"] = str(publication.open_image_connection_id)
    else:
        route["open_published_route"] = True
    task.result_summary = record_stage(task.result_summary, "request_received_at",
                                       at=request_received_at, create=True)
    task.result_summary = record_stage(task.result_summary, "submission_prepared_at")
    task.save(update_fields=["result_summary"])
    link.task = task
    link.snapshot = {"release": release, "admission": decision,
                     "parameters": request.params, "defaults": publication.defaults, "schema": publication.parameters,
                     "task_type": publication.task_type, "input_files": [item.model_dump() for item in body.input_files],
                     "model_version": publication.active_version, "input_schema": publication.input_schema,
                     "model_code": publication.model.code, "pricing_config": task.pricing_snapshot.get("model_pricing", {})}
    if body.max_points is not None:
        # Preserve the client's ceiling separately from the locked quotation.
        link.snapshot["native_max_points"] = body.max_points
    if publication.model.code == "dreamkey-seedance-2-5" and body.parameters.get("callback_url"):
        from .seedance_callbacks import reserve_callback
        reserve_callback(link, body.parameters["callback_url"])
    link.save(update_fields=["task"])
    from .open_key_budget import enforce as enforce_key_budget
    enforce_key_budget(caller, task=task)
    # The key ceiling can pin the settlement policy after the provisional link.
    release["effective_price_digest"] = registry.price_digest(task.pricing_snapshot)
    link.save(update_fields=["snapshot"])
    from .open_webhook_service import reserve
    reserve(link)
    # A broker outage leaves an accepted, recoverable pending job. It must never
    # roll back the link or cause a client retry to freeze the account twice.
    transaction.on_commit(partial(_dispatch_committed_task, task_pk=task.id), robust=True)
    return reads.one(link, caller)


def _dispatch_committed_task(task_pk):
    # Capture commit visibility before publishing. Recovery remains able to dispatch
    # if telemetry itself is temporarily unavailable.
    try:
        with transaction.atomic():
            task = GenerateTask.objects.select_for_update().only("result_summary").filter(pk=task_pk).first()
            if task:
                task.result_summary = record_stage(task.result_summary, "task_committed_at")
                task.result_summary = record_stage(task.result_summary, "dispatch_started_at")
                task.save(update_fields=["result_summary"])
    except Exception:
        # Neither SQL parameters nor request content belongs in timing diagnostics.
        import logging
        logging.getLogger("hidata.common.open_platform").warning("open_platform_timing_unavailable")
    return GenerateService.dispatch_task(task_pk=task_pk)


def get(caller, task_id):
    return reads.poll(caller, task_id)


def usage(caller, *, days=30, report_timezone="Asia/Shanghai"):
    from .open_dashboard_service import usage_report
    return usage_report(_rows(caller), days=days, report_timezone=report_timezone)


@transaction.atomic
def archive(caller, task_id, archived):
    row = _rows(caller).select_for_update(of=("self",)).filter(**{tasks.NUMBER_LOOKUP: task_id}).first()
    if not row:
        raise missing()
    if row.task.status not in {"success", "failed", "cancelled"}:
        raise OpenError(409, "task_in_progress", "进行中的请求不能移入回收站")
    row.snapshot = {**(row.snapshot or {}), "_console_archived": archived}
    row.save(update_fields=["snapshot"])
    return reads.one(row, caller)


def download(caller, task_id: str, file_id: int, range_header=None):
    from .open_platform_files import stream_file
    return stream_file(reads.download_file(caller, task_id, file_id), range_header)
