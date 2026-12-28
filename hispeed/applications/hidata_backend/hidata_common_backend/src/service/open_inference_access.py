"""Narrow an existing application credential. A scope can never grant access."""
from dataclasses import replace
import json
from typing import Annotated, Literal
from uuid import UUID

from django.db import connection
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .open_platform_errors import OpenError
from ..model.open_platform_model import OpenApiKey, OpenApiKeyBudget, OpenApplication
from ..model.system_model import SystemConfig
from ..model.users_model import User
from ..utils.exception import BusinessException
from .seedance_public import aliases, model_id

FAMILY_PREFIX = "hispeed.scope.v1."
ModelId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,99}$")]


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revision: int = Field(strict=True, ge=1)
    application: UUID
    mode: Literal["read", "invoke"]
    models: list[ModelId] | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def canonical(self):
        if self.models:
            ids = {model_id(value) for value in self.models}
            if len(ids) != len(self.models) or ids != set(self.models):
                raise ValueError("Use distinct public model IDs")
        return self


def _scope(application_id, value, status, is_public):
    try:
        scope = Scope.model_validate(value)
    except ValidationError:
        raise BusinessException("密钥权限配置无效", 503) from None
    if status != 1 or is_public or scope.application != application_id:
        raise BusinessException("密钥权限不可用", 403)
    return scope


def credential(digest, caller_type):
    """Read the key, active owner and current family policy in one PostgreSQL snapshot."""
    if connection.vendor != "postgresql":
        key = OpenApiKey.objects.select_related("application", "budget").filter(
            digest=digest, active=True, application__owner__status=1
        ).first()
        if not key:
            raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
        return bind(caller_type(key.application.owner_id, key.application_id, key.pk), key), key.last_used_at

    # Only the unique digest and config key are looked up. The outer joins
    # distinguish legacy keys and absent policies from broken or disabled ones.
    keys, apps, users, budgets, configs = (
        connection.ops.quote_name(model._meta.db_table)
        for model in (OpenApiKey, OpenApplication, User, OpenApiKeyBudget, SystemConfig)
    )
    with connection.cursor() as cursor:
        cursor.execute(f"""
            SELECT a.owner_id, k.application_id, k.id, k.last_used_at, k.budget_id,
                   b.application_id, s.id, s.config_value::text, s.status, s.is_public
            FROM {keys} k
            JOIN {apps} a ON a.id = k.application_id
            JOIN {users} u ON u.id = a.owner_id AND u.status = 1
            LEFT JOIN {budgets} b ON b.id = k.budget_id
            LEFT JOIN {configs} s ON s.config_key = (%s || k.budget_id::text)
            WHERE k.digest = %s AND k.active
        """, [FAMILY_PREFIX, digest])
        row = cursor.fetchone()
    if not row:
        raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    owner, app, key_id, last_used, budget, budget_app, config_id, value, status, public = row
    if budget is not None and budget_app != app:
        raise BusinessException("密钥预算关联无效", 403)
    scope = _scope(app, json.loads(value), status, public) if config_id is not None else None
    return caller_type(owner, app, key_id, family_id=budget, scope=scope), last_used


def bind(caller, key=None):
    """Also used for signed result URLs. Never trust scopes embedded in a ticket."""
    if caller.key_id is None:
        return caller
    if key is None:
        key = OpenApiKey.objects.select_related("budget").filter(
            pk=caller.key_id, active=True, application_id=caller.app_id,
            application__owner_id=caller.user_id, application__owner__status=1).first()
    if not key:
        raise OpenError(401, "invalid_api_key", "API Key 无效或已停用")
    scope = None
    if key.budget_id:
        if key.budget.application_id != key.application_id:
            raise BusinessException("密钥预算关联无效", 403)
        row = SystemConfig.objects.filter(config_key=FAMILY_PREFIX + str(key.budget_id)).first()
        if row is not None:
            scope = _scope(key.application_id, row.config_value, row.status, row.is_public)
    return replace(caller, family_id=key.budget_id, scope=scope)


def allowed(caller, public_id):
    scope = getattr(caller, "scope", None)
    return not scope or scope.models is None or model_id(public_id) in scope.models


def require_model(caller, public_id):
    if not allowed(caller, public_id):
        raise OpenError(404, "model_not_found", "模型未开放或当前账号无权使用")


def require_write(caller):
    if caller.scope and caller.scope.mode == "read":
        raise BusinessException("该密钥只允许读取", 403)


def restrict(caller, query):
    scope = getattr(caller, "scope", None)
    if not scope or scope.models is None:
        return query
    return query.filter(public_model__in=[name for item in scope.models for name in aliases(item)])
