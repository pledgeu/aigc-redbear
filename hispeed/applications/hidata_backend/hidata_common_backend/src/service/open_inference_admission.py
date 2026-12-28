"""Shared PostgreSQL admission for HiSpeed submissions, never for polling."""
from datetime import timedelta
from hashlib import sha256
from math import ceil
from typing import Annotated

from django.db import connection, DatabaseError
from django.db.models import Count, Min, Q
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..model.open_platform_model import OpenGeneration
from ..model.system_model import SystemConfig
from ..utils.exception import BusinessException
from .open_inference_access import ModelId
from .open_platform_limits import ACTIVE_STATUSES, _exceeded
from .seedance_public import aliases, model_id

CONFIG_KEY = "hispeed.inference.quotas.v1"
Positive = Annotated[int, Field(strict=True, ge=1, le=10**12)]
Dimension = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concurrency: Positive | None = None
    rpm: Positive | None = None

    @model_validator(mode="after")
    def bounded(self):
        if self.concurrency is None and self.rpm is None:
            raise ValueError("Specify a concurrency or RPM limit")
        return self


class Organization(Rule):
    members: list[Annotated[int, Field(strict=True, gt=0, le=2**63-1)]] = Field(min_length=1, max_length=10000)
    allowed_submission_models: list[ModelId] | None = Field(default=None, min_length=1, max_length=1000)


class TokenWindow(BaseModel):
    """A full, externally verified context bound. No character-count estimates."""
    model_config = ConfigDict(extra="forbid")
    capability_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    tokens_per_request: Positive
    tpm: Positive

    @model_validator(mode="after")
    def valid(self):
        if self.tpm < self.tokens_per_request:
            raise ValueError("One full request must fit the token budget")
        return self


class Quotas(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: Positive
    family: Rule | None = None
    organizations: dict[Dimension, Organization] = Field(default_factory=dict, max_length=1000)
    providers: dict[Dimension, Rule] = Field(default_factory=dict, max_length=1000)
    models: dict[ModelId, Rule] = Field(default_factory=dict, max_length=1000)
    chat: dict[ModelId, TokenWindow] = Field(default_factory=dict, max_length=1000)

    @model_validator(mode="after")
    def validate_groups(self):
        members = [member for group in self.organizations.values() for member in group.members]
        if len(members) != len(set(members)):
            raise ValueError("An account must belong to at most one organization")
        if any(key != model_id(key) for key in self.models.keys() | self.chat.keys()):
            raise ValueError("Use the canonical public model ID")
        for group in self.organizations.values():
            names = group.allowed_submission_models or []
            if set(names) != {model_id(name) for name in names} or len(names) != len(set(names)):
                raise ValueError("Use distinct public model IDs for each organization")
        return self


def _lock(identity, *, shared=False):
    if connection.vendor != "postgresql":
        return  # SQLite is only supported in isolated single-writer tests.
    digest = sha256(("hispeed.admission.v1/" + identity).encode()).digest()
    function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {function}(%s)", [int.from_bytes(digest[:8], "big", signed=True)])


def _quota_config():
    # All writers take the exclusive counterpart, including first installation.
    _lock(CONFIG_KEY, shared=True)
    row = SystemConfig.objects.filter(config_key=CONFIG_KEY).first()
    if row is None:
        return None
    if row.status != 1 or row.is_public:
        raise BusinessException("推理额度配置不可用", 503)
    try:
        return Quotas.model_validate(row.config_value)
    except ValidationError:
        raise BusinessException("推理额度配置无效", 503) from None


def _check(query, rule, start):
    active = Q(task__status__in=ACTIVE_STATUSES)
    recent = Q(task__created_at__gt=start)
    # A single configured dimension should only touch its own window. A long
    # running video consumes concurrency even after it leaves the RPM window.
    if rule.rpm is None:
        counts = {"running": query.filter(active).count()}
    elif rule.concurrency is None:
        counts = query.filter(recent).aggregate(submitted=Count("task_id"), oldest=Min("task__created_at"))
    else:
        counts = query.filter(active | recent).aggregate(
            running=Count("task_id", filter=active), submitted=Count("task_id", filter=recent),
            oldest=Min("task__created_at", filter=recent),
        )
    if rule.concurrency and counts["running"] >= rule.concurrency:
        _exceeded("在途请求已达到并发额度", 5)
    if rule.rpm and counts["submitted"] >= rule.rpm:
        _exceeded("请求已达到每分钟额度", ceil((counts["oldest"] - start).total_seconds()))


def enforce(caller, release, parameters):
    """After locking the owner and release, before creating or dispatching a task."""
    if not connection.in_atomic_block:
        raise RuntimeError("Inference admission requires the submission transaction")
    try:
        return _enforce(caller, release, parameters)
    except DatabaseError:
        # Let the outer transaction roll back the provisional idempotency link.
        raise BusinessException("推理额度服务暂不可用", 503) from None


def _enforce(caller, release, parameters):
    quotas = _quota_config()
    evidence = {"revision": quotas.revision if quotas else 0,
                "scope_revision": caller.scope.revision if caller.scope else 0}
    if not quotas:
        return evidence
    accepted = OpenGeneration.objects.filter(task__isnull=False)
    checks = {}
    if caller.key_id and quotas.family:
        family = Q(key__budget_id=caller.family_id) if caller.family_id else Q(key_id=caller.key_id)
        checks["family/" + str(caller.family_id or caller.key_id)] = (
            accepted.filter(family, application_id=caller.app_id), quotas.family)
    for name, group in quotas.organizations.items():
        if caller.user_id in group.members:
            if group.allowed_submission_models and release["public_id"] not in group.allowed_submission_models:
                raise BusinessException("组织未授权提交该模型", 403)
            evidence["organization"] = name
            checks["organization/" + name] = (accepted.filter(application__owner_id__in=group.members), group)
            break

    provider = release["provider_code"]
    if provider in quotas.providers:
        # An old task may predate the manifest. Count the current route as a
        # conservative fallback, even if the model has subsequently been rebound.
        tasks = accepted.filter(Q(snapshot__release__provider_code=provider) |
                                Q(task__model__provider__code=provider))
        checks["provider/" + provider] = (tasks, quotas.providers[provider])
    public_id = release["public_id"]
    by_model = accepted.filter(public_model__in=aliases(public_id))
    if public_id in quotas.models:
        checks["model/" + public_id] = (by_model, quotas.models[public_id])
    token_rule = quotas.chat.get(public_id)
    if token_rule:
        if (not release["protocols"].get("openai_chat", {}).get("available") or
                token_rule.capability_digest != release["capability_digest"]):
            raise BusinessException("聊天模型版本与额度配置不一致", 503)
        if parameters.get("max_tokens") is not None and parameters["max_tokens"] > token_rule.tokens_per_request:
            raise BusinessException("请求的输出上限超过模型上下文预算", 422)
        evidence["reserved_tokens"] = token_rule.tokens_per_request

    locks = set(checks)
    if token_rule:
        locks.add("model/" + public_id)
    for identity in sorted(locks):
        _lock(identity)
    # READ COMMITTED gives a fresh snapshot after the winning admission commits.
    now = timezone.now()
    if connection.vendor == "postgresql" and locks:
        with connection.cursor() as cursor:
            cursor.execute("SELECT clock_timestamp()")
            now = cursor.fetchone()[0]
    start = now - timedelta(minutes=1)
    for query, rule in checks.values():
        _check(query, rule, start)
    if token_rule:
        remaining = token_rule.tpm - token_rule.tokens_per_request
        for held in by_model.filter(task__created_at__gt=start).values_list(
                "snapshot__admission__reserved_tokens", flat=True).iterator(chunk_size=512):
            if type(held) is not int or held < 1:
                raise BusinessException("上一个窗口缺少可信 token 预留记录", 503)
            remaining -= held
            if remaining < 0:
                _exceeded("请求已达到每分钟 token 额度", 60)
    return evidence
