"""Administrator managed HiSpeed quotas; never trusts client supplied tiers."""
from pydantic import BaseModel, ConfigDict, Field, model_validator
from django.db import transaction
from ..model.system_model import SystemConfig
from ..model.users_model import User
from ..utils.exception import BusinessException

KEY = 'hispeed.operations.v1'

class Tier(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(pattern=r'^[a-z][a-z0-9_-]{0,30}$')
    name: str = Field(min_length=1, max_length=30)
    application_concurrency: int = Field(strict=True, ge=1, le=10000)
    account_concurrency: int = Field(strict=True, ge=1, le=10000)
    submissions_per_minute: int = Field(strict=True, ge=1, le=10000)

    @model_validator(mode='after')
    def bounds(self):
        if self.application_concurrency > self.account_concurrency:
            raise ValueError('应用并发不能超过账号并发')
        return self

class Policy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(default=0, strict=True, ge=0)
    default_tier: str
    tiers: list[Tier] = Field(min_length=1, max_length=20)

    @model_validator(mode='after')
    def ids(self):
        ids = [x.id for x in self.tiers]
        if len(set(ids)) != len(ids) or self.default_tier not in ids:
            raise ValueError('等级标识重复或默认等级不存在')
        return self


def policy():
    row = SystemConfig.objects.filter(config_key=KEY, status=1).first()
    if row:
        return Policy.model_validate(row.config_value)
    from .open_platform_limits import _limit
    return Policy(default_tier='bronze', tiers=[Tier(id='bronze', name='青铜',
        application_concurrency=min(_limit('OPEN_PLATFORM_APPLICATION_CONCURRENCY'), _limit('OPEN_PLATFORM_ACCOUNT_CONCURRENCY')),
        account_concurrency=_limit('OPEN_PLATFORM_ACCOUNT_CONCURRENCY'),
        submissions_per_minute=_limit('OPEN_PLATFORM_SUBMISSIONS_PER_MINUTE'))])


def save_policy(body):
    with transaction.atomic():
        row, _ = SystemConfig.objects.get_or_create(config_key=KEY, defaults={'config_value': policy().model_dump()})
        row = SystemConfig.objects.select_for_update().get(pk=row.pk)
        old = Policy.model_validate(row.config_value)
        if old.revision != body.revision:
            raise BusinessException('配置已变化，请刷新后重试', 409)
        # Existing assignments must remain valid when changing a tier definition.
        assigned = SystemConfig.objects.filter(config_key__startswith='hispeed.tier.user.', status=1)
        ids = {t.id for t in body.tiers}
        if any(x.config_value.get('tier') not in ids for x in assigned):
            raise BusinessException('请先迁移使用待删除等级的用户', 409)
        value = body.model_dump()
        value['revision'] += 1
        row.config_value, row.is_public = value, False
        row.save(update_fields=['config_value', 'is_public', 'updated_at'])
        return value


def assign(user_id, tier):
    with transaction.atomic():
        if not User.objects.select_for_update().filter(pk=user_id, status=1).exists():
            raise BusinessException('用户不存在或已停用', 404)
        # Serialize tier deletion with assignment.
        row, _ = SystemConfig.objects.get_or_create(config_key=KEY, defaults={'config_value': policy().model_dump()})
        row = SystemConfig.objects.select_for_update().get(pk=row.pk)
        if tier not in {t.id for t in Policy.model_validate(row.config_value).tiers}:
            raise BusinessException('等级不存在', 422)
        SystemConfig.objects.update_or_create(config_key=f'hispeed.tier.user.{user_id}',
            defaults={'config_value': {'tier': tier}, 'is_public': False, 'status': 1})
    return entitlement(user_id)


def entitlement(user_id):
    config = policy()
    row = SystemConfig.objects.filter(config_key=f'hispeed.tier.user.{user_id}', status=1).first()
    tier_id = row.config_value.get('tier') if row else config.default_tier
    tier = next((t for t in config.tiers if t.id == tier_id), None)
    if tier is None:
        raise BusinessException('用户等级配置无效', 503)
    return {**tier.model_dump(), 'revision': config.revision}


def hidden_models():
    return [r.config_value['public_id'] for r in
        SystemConfig.objects.filter(config_key__startswith='hispeed.hidden.', status=1)
        if r.config_value.get('hidden') is True and isinstance(r.config_value.get('public_id'), str)]
