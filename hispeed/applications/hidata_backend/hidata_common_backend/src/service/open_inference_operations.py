"""Private operator commands, without public routes or permission to move funds."""
from datetime import timedelta
import json

from django.db import transaction
from django.db.models import OuterRef, Subquery, F
from django.db.models.functions import TruncMinute

from ..model.generation_model import GenerateTaskOutput
from ..model.open_platform_model import OpenApiKey, OpenGeneration, OpenModelPublication
from ..model.system_model import SystemConfig
from ..model.users_model import User
from ..utils.exception import BusinessException
from . import open_inference_access as access
from . import open_inference_admission as admission
from . import open_inference_registry as registry
from .seedance_public import model_id, stored_id


def release(public_id, *, lock=False):
    from .open_platform_service import _model_info
    from .open_publications import find
    row = find(stored_id(public_id), lock=lock)
    if not row:
        raise BusinessException("模型未启用", 404)
    if lock:
        registry.pin_release(row)
    return registry.manifest(row, _model_info(row))


def _check_models(names):
    ids = {stored_id(name) for name in names}
    if ids and OpenModelPublication.objects.filter(public_id__in=ids).count() != len(ids):
        raise BusinessException("模型 ID 不存在", 422)


def _check_targets(quotas):
    from ..model.ai_model import AiProvider
    _check_models(quotas.models)
    if AiProvider.objects.filter(code__in=quotas.providers).count() != len(quotas.providers):
        raise BusinessException("供应商标识不存在", 422)
    for group in quotas.organizations.values():
        _check_models(group.allowed_submission_models or [])
        if User.objects.filter(pk__in=group.members).count() != len(group.members):
            raise BusinessException("组织存在未知账户", 422)
    for name, rule in quotas.chat.items():
        profile = release(name)
        if (not profile["protocols"].get("openai_chat", {}).get("available")
                or rule.capability_digest != profile["capability_digest"]):
            raise BusinessException("请核对聊天模型版本和能力摘要", 409)


def _save(name, data, apply):
    row = SystemConfig.objects.select_for_update().filter(config_key=name).first()
    old = row.config_value if row else {}
    if data.revision != old.get("revision", 0) + 1:
        raise BusinessException("策略版本不连续，请重新读取", 409)
    value = data.model_dump(mode="json", exclude_none=True)
    summary = {"config": name, "revision": data.revision, "applied": apply,
               "previous": old, "proposed": value}
    if apply:
        # Preserve prior versions for review. Reverting installs a new revision.
        SystemConfig.objects.create(config_key=f"{name}.v{data.revision}", config_value=value, is_public=False)
        SystemConfig.objects.update_or_create(config_key=name, defaults={
            "config_value": value, "is_public": False, "status": 1})
    return summary


@transaction.atomic
def configure_quotas(payload, *, apply=False):
    quotas = admission.Quotas.model_validate(payload)
    _check_targets(quotas)
    admission._lock(admission.CONFIG_KEY)
    return _save(admission.CONFIG_KEY, quotas, apply)


@transaction.atomic
def configure_scope(key_id, payload, *, apply=False):
    from .open_key_budget import ensure_family
    scope = access.Scope.model_validate(payload)
    _check_models(scope.models or [])
    owner_id = OpenApiKey.objects.filter(pk=key_id).values_list("application__owner_id", flat=True).first()
    owner = User.objects.select_for_update().filter(pk=owner_id, status=1).first()
    key = OpenApiKey.objects.select_for_update().filter(
        pk=key_id, application_id=scope.application, active=True).first()
    if not owner or not key or key.application.owner_id != owner.pk:
        raise BusinessException("密钥或所属应用无效", 404)
    if not key.budget_id and not apply:
        if scope.revision != 1:
            raise BusinessException("历史密钥必须从版本 1 开始", 409)
        return {"config": None, "revision": 1, "applied": False, "create_family": True,
                "proposed": scope.model_dump(mode="json", exclude_none=True)}
    family = ensure_family(key)
    if family.application_id != key.application_id:
        raise BusinessException("密钥预算关联无效", 409)
    return _save(access.FAMILY_PREFIX + str(family.pk), scope, apply)


def _tokens(content):
    try:
        value = json.loads(content)
        usage = value.get("usage") if value.get("object") == "chat.completion" else None
        if not isinstance(usage, dict):
            return None
        counters = [usage[name] for name in ("prompt_tokens", "completion_tokens", "total_tokens")]
        if all(type(n) is int and n >= 0 for n in counters) and sum(counters[:2]) == counters[2]:
            return counters
    except (AttributeError, TypeError, ValueError, KeyError, RecursionError):
        pass
    return None


def usage_minutes(start, end):
    """Stream minute-level accepted work. No task IDs, prompts, keys or URLs in reports."""
    if start.tzinfo is None or end.tzinfo is None or not timedelta(0) < end - start <= timedelta(days=1):
        raise ValueError("Specify a positive, timezone-aware window of up to one day")
    text = GenerateTaskOutput.objects.filter(task_id=OuterRef("task_id"), user_id=OuterRef("task__user_id"),
                                             output_type="text").order_by("pk").values("content")[:1]
    rows = (OpenGeneration.objects.filter(task__created_at__gte=start, task__created_at__lt=end,
                                          task__user_id=F("application__owner_id"))
            .annotate(minute=TruncMinute("task__created_at"), result_text=Subquery(text))
            .values_list("minute", "task__user_id", "key_id", "public_model", "task__status",
                         "snapshot__release__protocols__openai_chat__available",
                         "snapshot__admission__reserved_tokens", "result_text")
            .order_by("minute", "id"))
    bucket: dict = {}
    current = None
    for minute, owner, key_id, name, status, chat, hold, result in rows.iterator(chunk_size=64):
        if current != minute:
            yield from bucket.values()
            bucket.clear()
            current = minute
        name = model_id(name)
        item = bucket.setdefault((owner, key_id, name), {
            "minute": minute.isoformat(), "account_id": owner, "key_id": str(key_id) if key_id else None,
            "model": name, "requests": 0, "succeeded": 0, "reserved_tokens": 0, "metered": 0,
            "missing_usage": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            "above_reservation": 0})
        item["requests"] += 1
        if type(hold) is int:
            item["reserved_tokens"] += hold
        if status == "success":
            item["succeeded"] += 1
            tokens = _tokens(result) if result else None
            if tokens and (chat is True or chat is None):
                item["metered"] += 1
                for field, amount in zip(("prompt_tokens", "completion_tokens", "total_tokens"), tokens):
                    item[field] += amount
                if type(hold) is int and tokens[2] > hold:
                    item["above_reservation"] += 1
            elif chat is True:
                item["missing_usage"] += 1
    yield from bucket.values()
