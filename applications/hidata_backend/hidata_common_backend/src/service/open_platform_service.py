"""Account-owned applications, published image models and their generation tasks."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation, localcontext
from functools import partial
from contextlib import contextmanager
from uuid import UUID

from django.db import transaction
from django.db.models import BooleanField, Count, F, Func, Sum
from django.db.models import Q
from django.utils import timezone

from ..model.generation_model import GenerateTask, GenerateTaskOutput
from ..model.open_image_connection_model import OpenImageConnection
from ..model.open_platform_model import OpenApiKey, OpenApiKeyBudget, OpenApplication, OpenGeneration, OpenModelPublication
from ..schema.generation_schema import GenerateTaskCreateSchema
from ..schema.open_platform_schema import GenerationRequest, PARAMETERS_BY_TASK, resolve_parameters
from ..utils.exception import BusinessException
from .generation_service import GenerateService
from .generation_policy import GENERATION_TASK_RULES
from .model_access_service import select_generation_model
from .open_platform_files import file_rules, require_app_files, validate_file_roles, validate_owned_file_types
from .open_platform_limits import enforce_submission_limits
from .open_publication_contract import resolve_publication_parameters
from .open_platform_timing import REQUEST_STARTED_AT, record_stage
from applications.hidata_backend.shared.providers.open_image_protocol import PROTOCOL, image_parameters


class OpenError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False, details: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.retryable = status, code, message, retryable
        self.details = details


def missing():
    return OpenError(404, "not_found", "资源不存在")


STATUSES = {"pending": "queued", "processing": "running", "success": "succeeded",
            "failed": "failed", "cancelled": "cancelled"}


@dataclass(frozen=True)
class Caller:
    user_id: int
    app_id: UUID
    key_id: UUID | None = None

    @property
    def base(self):
        return "/api/open/v1" if self.key_id else f"/api/developers/applications/{self.app_id}"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(secret: str) -> Caller:
    if not secret.startswith("hd_live_") or len(secret) != 51:
        raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    key = OpenApiKey.objects.select_related("application").filter(
        digest=_digest(secret), active=True, application__owner__status=1
    ).first()
    if not key:
        raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    OpenApiKey.objects.filter(pk=key.pk, active=True).update(last_used_at=timezone.now())
    return Caller(key.application.owner_id, key.application_id, key.id)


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
    field = 'task_no' if any(f.name == 'task_no' for f in GenerateTask._meta.fields) else 'task_id'
    row = OpenGeneration.objects.filter(application__owner_id=user_id,
        **{'task__'+field: public_task_id}).values('application_id').first()
    if not row:raise missing()
    return row


KEY_FIELDS = ("id", "name", "prefix", "active", "created_at", "last_used_at")


def _key_info(key, *, budget_usage=None):
    from .open_key_budget import info
    return {**{field: getattr(key, field) for field in KEY_FIELDS}, **info(key, budget_usage)}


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


def _catalog():
    from ..model.open_media_connection_model import OpenMediaConnection
    media_ids = OpenMediaConnection.objects.filter(enabled=True).values("id")
    eligible_connection = OpenImageConnection.objects.filter(enabled=True, protocol=PROTOCOL).values("id")
    return OpenModelPublication.objects.select_related("model__provider").filter(
        enabled=True, model__status=1, model__provider__status=1, task_type__in=PARAMETERS_BY_TASK
    ).filter((Q(open_image_connection_id__isnull=True, open_media_connection_id__isnull=True) & ~Q(model__provider__code__in=(PROTOCOL, "open_media_v1"))) |
             Q(open_image_connection_id__in=eligible_connection, model__provider__code=PROTOCOL, task_type="text_to_image") |
             Q(open_media_connection_id__in=media_ids, model__provider__code="open_media_v1"))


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
    snapshot = active_snapshot(publication)
    pricing = snapshot["pricing_config"] if pin_price else None
    from ..utils.open_image_context import published_sale_request
    from .open_platform_pricing import multiplier as price_multiplier
    multiplier = price_multiplier(snapshot)
    with context, published_sale_request(multiplier), published_pricing_request(publication.model.code, pricing), published_parameter_request(
        publication.model.code, (publication.input_schema or {}).get("properties", {})
    ), published_runtime_request(publication.model.code, runtime_connection(publication.open_media_connection_id)):
        yield


def _task_compatible(publication):
    rule = GENERATION_TASK_RULES[publication.task_type]
    if (publication.model.model_type != rule["model_type"] or
            rule["required_input_type"] not in (publication.model.input_types or []) or
            rule["output_type"] not in (publication.model.output_types or [])):
        return False
    return True


def _usable(publication, user_id):
    if not _task_compatible(publication):
        return False
    try:
        with _published_request(publication, pin_price=False):
            return select_generation_model(user_id, publication.model.code) is not None
    except BusinessException as exc:
        if exc.status_code in (403, 404, 503):
            return False
        raise


def _publication(user_id, public_id, *, lock=False):
    query = _catalog().filter(public_id=public_id)
    row = (query.select_for_update(of=("self",)) if lock else query).first()
    if not row or not _usable(row, user_id):
        raise OpenError(404, "model_not_found", "模型未开放或当前账号无权使用")
    return row


_UNRESOLVED = object()


def _model_info(row, *, runtime=_UNRESOLVED):
    from .open_runtime_service import runtime_connection, public_supplier
    connection = runtime_connection(row.open_media_connection_id) if runtime is _UNRESOLVED else runtime
    from .open_platform_pricing import public_price
    from .open_publication_version_service import active_snapshot
    price = public_price({"retail_multiplier": row._retail_multiplier} if hasattr(row, '_retail_multiplier') else active_snapshot(row))
    supplier = public_supplier(connection)
    if supplier:
        supplier = {**supplier, "pricing_mode": price["mode"], "markup": price["multiplier"],
            "price_note": f"成本 × {price['multiplier']}；按提交时锁定定价结算，积分向上取整"}
    info = {"id": row.public_id, "name": row.display_name, "description": row.description,
            "parameters": row.input_schema.get("properties", row.parameters),
            "defaults": ({**{name: spec["default"] for name, spec in row.input_schema.get("properties", {}).items() if isinstance(spec, dict) and "default" in spec}, **row.defaults}
                         if row.input_schema else resolve_parameters(row.parameters, row.defaults, {})),
            "input_schema": row.input_schema or {"type": "object", "properties": row.parameters, "additionalProperties": False},
            "model_version": row.active_version,
            "modality": row.model.model_type, "task_type": row.task_type, "file_inputs": file_rules(row, runtime=connection),
            "pricing_unit": "points", "supplier": supplier, "pricing": price,
            "published_at": getattr(row, "created_at", None)}
    from .openai_image_service import supports_generation, supports_edit
    from applications.hidata_backend.shared.providers.open_chat_protocol import enabled as chat_enabled, schema as chat_schema
    if chat_enabled(connection):
        info['input_schema'] = chat_schema(info['input_schema'])
        info['parameters'] = info['input_schema']['properties']
    from .open_compat_service import PREFIX, SDK_BASE, _flat_collision
    media_available = info['modality'] != 'text' or (supplier or {}).get('category') in {'audio', 'chat'}
    info['protocols'] = {
        'native': {'available': media_available, 'base_path': '/api/open/v1',
                   'model': row.public_id, 'submit_path': '/generations'},
        'openai_images': {'available': supports_generation(info), 'base_path': '/api/open/v1',
                          'model': row.public_id, 'submit_path': '/images/generations'},
        'openai_chat': {'available': chat_enabled(connection), 'base_path': '/api/open/v1',
                        'model': row.public_id, 'submit_path': '/chat/completions', 'stream': True},
        'openai_image_edits': {'available': supports_edit(info), 'base_path': '/api/open/v1',
                               'model': row.public_id, 'submit_path': '/images/edits'},
        'wavespeed': {'available': media_available and not _flat_collision(info),
                      'base_path': PREFIX, 'sdk_base_path': SDK_BASE,
                      'model': 'hispeed/' + row.public_id, 'submit_path': '/hispeed/' + row.public_id},
    }
    return info


def models(user_id):
    from ..model.open_media_connection_model import OpenMediaConnection
    from ..model.system_model import SystemConfig
    from .model_access_service import ModelAccess, access_key, is_allowed
    from applications.hidata_backend.shared.providers.open_runtime_protocol import PROTOCOL as RUNTIME_PROTOCOL
    from .open_platform_operations import hidden_models
    from django.db.models import OuterRef, Subquery
    from ..model.open_platform_model import OpenModelPublicationVersion
    retail_value = OpenModelPublicationVersion.objects.filter(publication_id=OuterRef('pk'),
        version=OuterRef('active_version')).values('snapshot__retail_multiplier')[:1]
    rows = list(_catalog().annotate(_retail_multiplier=Subquery(retail_value))
        .exclude(public_id__in=hidden_models()).order_by("public_id"))
    if not rows:
        return {"items": []}
    # Published requests pin their exact provider/model before model selection;
    # no family routing/fallback is involved. Read that same live model ACL once
    # for this request; do not share a user's visibility decision through a cache.
    policies = {item.config_key: ModelAccess.model_validate(item.config_value)
        for item in SystemConfig.objects.filter(config_key__in=[access_key(row.model.code) for row in rows], status=1)}
    connections = OpenMediaConnection.objects.filter(protocol=RUNTIME_PROTOCOL,
        pk__in={row.open_media_connection_id for row in rows if row.open_media_connection_id}).in_bulk()
    return {"items": [_model_info(row, runtime=connections.get(row.open_media_connection_id)) for row in rows
        if _task_compatible(row) and is_allowed(policies.get(access_key(row.model.code), ModelAccess()), user_id)]}


def model(user_id, public_id):
    return _model_info(_publication(user_id, public_id))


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


def _prepare(caller, body, *, lock=False):
    row = _publication(caller.user_id, body.model, lock=lock)
    from .open_runtime_service import runtime_connection
    runtime = runtime_connection(row.open_media_connection_id)
    from applications.hidata_backend.shared.providers.open_chat_protocol import enabled as chat_enabled, schema as chat_schema
    if chat_enabled(runtime):
        # This freshly loaded publication is never saved by the request path.
        row.input_schema = chat_schema(row.input_schema)
    # Only configured chat and audio runtimes have a supported paid execution path.
    if row.model.model_type == "text" and not (runtime and runtime.catalog.get("category") in {"audio", "chat"}):
        raise OpenError(422, "text_models_external", "文本模型请前往 https://openhirouter.com 使用；HiSpeed 仅提供图片、视频与音频模型接入",
                        details={"url": "https://openhirouter.com"})
    try:
        params = resolve_publication_parameters(row, body.parameters)
        validate_file_roles(body.input_files, file_rules(row))
        if row.open_image_connection_id:
            if params.keys() - {"size", "quality"}:
                raise ValueError("此模型仅支持 size 和 quality")
            image_parameters({**(row.model.default_params or {}), **params})
        from .open_runtime_service import runtime_connection, validate_voice_access
        runtime = runtime_connection(row.open_media_connection_id)
        validate_voice_access(caller, runtime, params)
        if runtime and len(body.prompt) > runtime.catalog["max_prompt_chars"]:
            raise ValueError("提示词超过此模型允许的长度")
        if not runtime and row.task_type.endswith("_to_video") and "duration" in params:
            if type(params["duration"]) is not int or not 1 <= params["duration"] <= 60:
                raise ValueError("视频时长需为 1 至 60 整秒")
        if row.task_type == "text_to_audio":
            _validate_audio(row.model, params, body.prompt)
    except ValueError as exc:
        raise OpenError(422, "invalid_parameter", str(exc)) from exc
    require_app_files(caller.user_id, caller.app_id, [item.file_id for item in body.input_files])
    validate_owned_file_types(caller, row, body.input_files, file_rules(row))
    request = GenerateTaskCreateSchema(model_code=row.model.code, prompt=body.prompt, task_type=row.task_type,
                                       input_files=[item.model_dump() for item in body.input_files], params=params)
    with _published_request(row):
        quote, prepared = GenerateService._quote_prepared_request(user_id=caller.user_id, request=request)
    return row, request, quote, prepared


def quote(caller, body):
    _, _, receipt, _prepared = _prepare(caller, body)
    return {"quoted_points": receipt.quoted_point, "expires_at": receipt.expires_at}


def _rows(caller):
    return OpenGeneration.objects.select_related("task").filter(
        application_id=caller.app_id, task__user_id=caller.user_id
    )


def _output_files(rows, caller):
    ids = [row.task_id for row in rows if row.task.status == "success"]
    outputs = {}
    if ids:
        owned = GenerateTaskOutput.objects.filter(task_id__in=ids, user_id=caller.user_id, output_type__in=("image","audio","video"),
                                                  file__file_type=F("output_type"), file__user_id=caller.user_id, file__status=1)
        for item in owned.order_by("sort_order", "id").values("task_id", "file_id", "output_type"):
            outputs.setdefault(item["task_id"], []).append((item["file_id"], item["output_type"]))
    return outputs


def _text_outputs(task, user_id):
    if task.status != "success" or task.task_type != "text_to_text":
        return []
    return list(GenerateTaskOutput.objects.filter(task_id=task.pk, user_id=user_id, output_type="text")
                .order_by("sort_order", "id").values("content"))


def _billing(task):
    snapshot = task.pricing_snapshot or {}
    from .open_platform_pricing import SOURCE
    if snapshot.get("commercial", {}).get("source") not in {"hispeed_supplier_original", SOURCE}:
        return None
    settlement = snapshot.get("settlement_result", {})
    policy = snapshot.get("policy")
    settled = task.status in {"success", "failed", "cancelled"}
    point_value = None
    charged_amount = None
    try:
        value = Decimal(str(policy.get("point_value_cny") if isinstance(policy, dict) else None))
        if value.is_finite() and value > 0:
            point_value = str(value)
            if settled:
                # The task's saved policy fixes the conversion rate. Never use
                # today's policy or the pre-rounding supplier sale amount.
                with localcontext() as context:
                    context.prec = max(28, len(str(task.cost_point)) + len(value.as_tuple().digits))
                    charged_amount = format(value * task.cost_point, "f")
    except (InvalidOperation, TypeError, ValueError):
        # Historical snapshots without a rate remain readable and explicit.
        pass
    return {"currency": "CNY", "supplier_cost": settlement.get("provider_cost_cny"),
            **({"cost_source": settlement.get("cost_source"),
                "multiplier": snapshot["commercial"]["sale"]["multiplier"]}
               if snapshot.get("commercial", {}).get("source") == SOURCE else {}),
            "sale_amount": settlement.get("sale_amount_cny"), "price_mode": "supplier_original" if snapshot.get("commercial", {}).get("sale", {}).get("multiplier", "1") == "1" else "configured",
            "point_value": point_value, "charged_amount": charged_amount, "settled": settled,
            "capped_at_quote": bool(settlement.get("capped_at_quote", False))}


class _ProviderResultIsObject(Func):
    """Match a completed checkpoint's JSON object on production and test databases."""

    output_field = BooleanField()
    template = "(jsonb_typeof(%(expressions)s -> '_provider_job' -> 'result') = 'object')"

    def as_sqlite(self, compiler, connection, **extra_context):
        return super().as_sql(compiler, connection,
            template="(JSON_TYPE(%(expressions)s, '$._provider_job.result') = 'object')", **extra_context)


def _public_task_status(task):
    if task.status != "pending":
        return STATUSES[task.status]
    job = (task.result_summary or {}).get("_provider_job") or {}
    if job.get("reconciliation_manual_required"):
        return "queued"
    # Pending is also the worker's polling schedule state. An accepted supplier
    # job is already running even while no worker currently holds its claim.
    accepted = task.provider_task_id or job.get("provider_task_id")
    completed = job.get("phase") == "completed" and isinstance(job.get("result"), dict)
    return "running" if accepted or completed else "queued"


def _describe(row, caller, file_ids):
    task = row.task
    reconciliation_required = task.status in {"pending", "processing"} and (
        (task.result_summary or {}).get("_provider_job", {}).get("reconciliation_required") is True
        or task.error_code in {"PROVIDER_RECONCILIATION_REQUIRED", "PROVIDER_SUBMISSION_UNKNOWN"}
    )
    status_url = f"{caller.base}/generations/{task.task_id}"
    error = None
    if task.status == "failed":
        error = {"code": "generation_failed", "message": "生成失败，请按任务 ID 查询或联系支持。", "retryable": False}
    return {"task_id": task.task_id, "model": row.public_model, "source": row.source,
            "prompt": task.prompt, "parameters": row.snapshot.get("parameters", {}),
            "task_type": row.snapshot.get("task_type", task.task_type), "input_files": row.snapshot.get("input_files", []),
            "status": _public_task_status(task), "charged_points": task.cost_point, "quoted_points": task.quoted_point,
            "reconciliation_required": reconciliation_required,
            "reconciliation_manual_required": reconciliation_required and (
                (task.result_summary or {}).get("_provider_job", {}).get("reconciliation_manual_required") is True
                or task.error_code == "PROVIDER_SUBMISSION_UNKNOWN"),
            "created_at": task.created_at, "finished_at": task.finished_at, "error": error, "status_url": status_url,
            "archived": bool((row.snapshot or {}).get("_console_archived", False)),
            "outputs": [{"file_id": pk, "type": kind, "url": f"{status_url}/outputs/{pk}"} for pk, kind in file_ids],
            "text_outputs": _text_outputs(task, caller.user_id),
            "billing": _billing(task)}


def _one(row, caller):
    return _describe(row, caller, _output_files([row], caller).get(row.task_id, []))


@transaction.atomic
def create(caller: Caller, body: GenerationRequest, idempotency_key: str | None):
    request_received_at = REQUEST_STARTED_AT.get() or timezone.now()
    # The v1 fingerprint predates input_files. An omitted/empty list still replays the original image task.
    payload = body.model_dump(exclude={"input_files"} if not body.input_files else set())
    fingerprint = _digest(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    # get_or_create uses the unique index for races on the same application and key.
    # No other submission waits on this row. On failure the reservation rolls back.
    link, new = OpenGeneration.objects.get_or_create(
        application_id=caller.app_id, idempotency_digest=_digest(idempotency_key or secrets.token_urlsafe(32)),
        defaults={"key_id": caller.key_id, "source": "api" if caller.key_id else "playground",
                  "public_model": body.model, "request_hash": fingerprint},
    )
    if not new:
        if link.request_hash != fingerprint:
            raise OpenError(409, "idempotency_conflict", "同一幂等键已用于不同的请求")
        return _one(link, caller)

    enforce_submission_limits(caller)
    publication, request, receipt, prepared = _prepare(caller, body, lock=True)
    if body.max_points is not None and receipt.quoted_point > body.max_points:
        raise OpenError(409, "budget_exceeded", "预计积分超过 max_points")
    with _published_request(publication):
        detail = GenerateService._create_task(user_id=caller.user_id, request=request, idempotency_key=f"open:{link.pk}",
            quote_token=receipt.quote_token, expected_quote=receipt.quoted_point, prepared_request=prepared)
    task = GenerateTask.objects.get(pk=detail.id, user_id=caller.user_id)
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
    elif publication.open_image_connection_id:
        route["open_image_connection_id"] = str(publication.open_image_connection_id)
    else:
        route["open_published_route"] = True
    task.result_summary = record_stage(task.result_summary, "request_received_at",
                                       at=request_received_at, create=True)
    task.result_summary = record_stage(task.result_summary, "submission_prepared_at")
    task.save(update_fields=["result_summary"])
    link.task = task
    link.snapshot = {"parameters": request.params, "defaults": publication.defaults, "schema": publication.parameters,
                     "task_type": publication.task_type, "input_files": [item.model_dump() for item in body.input_files],
                     "model_version": publication.active_version, "input_schema": publication.input_schema,
                     "model_code": publication.model.code, "pricing_config": task.pricing_snapshot.get("model_pricing", {})}
    link.save(update_fields=["task", "snapshot"])
    from .open_key_budget import enforce as enforce_key_budget
    enforce_key_budget(caller, task=task)
    from .open_webhook_service import reserve
    reserve(link)
    # A broker outage leaves an accepted, recoverable pending job. It must never
    # roll back the link or cause a client retry to freeze the account twice.
    transaction.on_commit(partial(_dispatch_committed_task, task_pk=task.id), robust=True)
    return _one(link, caller)


def _dispatch_committed_task(task_pk):
    # Capture commit visibility before publishing. Recovery remains able to dispatch
    # if telemetry itself is temporarily unavailable.
    try:
        with transaction.atomic():
            task = GenerateTask.objects.select_for_update().filter(pk=task_pk).first()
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
    row = _rows(caller).filter(task__task_id=task_id).first()
    if not row:
        raise missing()
    return _one(row, caller)


def history(caller, *, limit, offset, model_id=None, status=None, source=None, task_id=None, archived=None):
    query = _rows(caller)
    if model_id:
        query = query.filter(public_model=model_id)
    if status:
        if status in {"queued", "running"}:
            query = query.alias(_completed_result_is_object=_ProviderResultIsObject("task__result_summary"))
            not_manual = (Q(task__result_summary___provider_job__reconciliation_manual_required__isnull=True)
                | Q(task__result_summary___provider_job__reconciliation_manual_required=False)
                | Q(task__result_summary___provider_job__reconciliation_manual_required=None))
            accepted = (Q(task__provider_task_id__isnull=False) & ~Q(task__provider_task_id="")) | (
                Q(task__result_summary___provider_job__provider_task_id__isnull=False)
                & ~Q(task__result_summary___provider_job__provider_task_id="")
                & ~Q(task__result_summary___provider_job__provider_task_id=None))
            completed = Q(task__result_summary___provider_job__phase="completed", _completed_result_is_object=True)
            pending_running = Q(task__status="pending") & not_manual & (accepted | completed)
            if status == "running":
                query = query.filter(Q(task__status="processing") | pending_running)
            else:
                # Subquery exclusion preserves missing JSON keys and SQL NULLs.
                running_ids = query.filter(pending_running).values("pk")
                query = query.filter(task__status="pending").exclude(pk__in=running_ids)
        else:
            internal_status = next(k for k, v in STATUSES.items() if v == status)
            query = query.filter(task__status=internal_status)
    if source:
        query = query.filter(source=source)
    if task_id:
        query = query.filter(task__task_id__icontains=task_id)
    if archived is True:
        query = query.filter(snapshot___console_archived=True)
    elif archived is False:
        # Negated JSON lookups exclude missing keys in SQL; keep old snapshots.
        query = query.filter(Q(snapshot___console_archived=False) | ~Q(snapshot__has_key="_console_archived"))
    rows = list(query.order_by("-created_at", "-id")[offset:offset + limit])
    outputs = _output_files(rows, caller)
    return {"items": [_describe(row, caller, outputs.get(row.task_id, [])) for row in rows], "total": query.count()}


def usage(caller, *, days=30, report_timezone="Asia/Shanghai"):
    from .open_dashboard_service import usage_report
    return usage_report(_rows(caller), days=days, report_timezone=report_timezone)


@transaction.atomic
def archive(caller, task_id, archived):
    row = _rows(caller).select_for_update(of=("self",)).filter(task__task_id=task_id).first()
    if not row:
        raise missing()
    if row.task.status not in {"success", "failed", "cancelled"}:
        raise OpenError(409, "task_in_progress", "进行中的请求不能移入回收站")
    row.snapshot = {**(row.snapshot or {}), "_console_archived": archived}
    row.save(update_fields=["snapshot"])
    return _one(row, caller)


def download(caller, task_id: str, file_id: int, range_header=None):
    row = _rows(caller).filter(task__task_id=task_id, task__status="success").first()
    if not row:
        raise missing()
    output = GenerateTaskOutput.objects.select_related("file").filter(
        task_id=row.task_id, user_id=caller.user_id, output_type__in=("image","audio","video"), file_id=file_id,
        file__user_id=caller.user_id, file__status=1, file__file_type=F("output_type"),
    ).first()
    if not output:
        raise missing()
    import alibabacloud_oss_v2 as oss
    from ..config.oss_client import oss_client
    from ..config.settings import settings
    from ..utils.oss_util import OssUtil
    from .media_content_service import stream_image_content, stream_open_audio_video

    def open_object(path, byte_range=None):
        if output.file.storage_type == "local" and output.file.metadata.get("hispeed_local"):
            from .open_local_storage import open_object as open_local
            return open_local(path, byte_range)
        key = OssUtil._validate_object_key(path)
        try:
            result = oss_client.get_object(oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=key,
                                                                       **({"range_header": byte_range} if byte_range else {})))
            if byte_range and result.content_range != f"bytes {byte_range[6:]}/{output.file.file_size}":
                result.body.close()
                raise OpenError(503, "download_unavailable", "文件范围暂不可用", retryable=True)
            return result.body
        except oss.exceptions.ServiceError as exc:
            if exc.status_code == 404:
                raise missing() from None
            raise OpenError(503, "download_unavailable", "文件暂不可用", retryable=True) from None

    if output.output_type == "image":
        return stream_image_content(output.file, open_object)
    return stream_open_audio_video(output.file, open_object, range_header)
