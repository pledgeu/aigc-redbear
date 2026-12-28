"""Exact key spending from the original task ledger, including in-flight holds.

No second settlement ledger: pending tasks reserve their locked quotes and
completion replaces those holds with actual charges. The owner lock serializes
admission, edits and rotation. Settlement can only reduce the reserved quote.
"""
from decimal import Decimal, InvalidOperation, localcontext
from copy import deepcopy

from django.db import connection
from django.db.models import (BigIntegerField, Case, Count, DecimalField, ExpressionWrapper,
    F, Func, Q, Sum, UUIDField, Value, When)
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, Greatest

from .open_platform_errors import OpenError
from ..model.open_platform_model import OpenApiKey, OpenApiKeyBudget, OpenGeneration
from ..model.users_model import User
from ..utils.exception import BusinessException

ACTIVE = ('pending', 'processing')
MONEY = DecimalField(max_digits=38, decimal_places=6)


class ExactNumeric(Func):
    # The policy schema permits arbitrary decimal scales. A NUMERIC(p,s) cast
    # would silently round historical point values and undercount key spending.
    template = '(%(expressions)s)::numeric'
    output_field = MONEY


def exact_sum(*values):
    with localcontext() as ctx:
        integer = max((max(len(v.as_tuple().digits)+v.as_tuple().exponent, 0) for v in values), default=0)
        places = max((max(-v.as_tuple().exponent, 0) for v in values), default=0)
        ctx.prec = max(64, integer+places+len(values)+1)
        return sum(values, Decimal('0'))


def _invalid():
    raise BusinessException('密钥消费记录的金额快照无效，请联系管理员核对', 503)


def text(amount):
    if amount is None:return None
    value = Decimal(amount)
    if not value.is_finite() or value < 0:_invalid()
    return format(value, 'f')


def lock_owner(caller):
    if not User.objects.select_for_update(no_key=True).filter(pk=caller.user_id, status=1).exists():
        raise BusinessException('账号当前不可用', 403)


def totals(query):
    """Use NUMERIC on PostgreSQL; avoid SQLite's monetary floating-point SUM."""
    query = query.filter(task__isnull=False, key_id__isnull=False)
    if connection.vendor != 'postgresql':
        result: dict[object, dict[str, Decimal]] = {}
        for budget_id, key_id, status, cost, quote, unit in query.values_list(
            'key__budget_id', 'key_id', 'task__status', 'task__cost_point',
            'task__quoted_point', 'task__pricing_snapshot__policy__point_value_cny',
        ):
            hold = max(quote - cost, 0) if status in ACTIVE else 0
            if cost < 0 or quote < 0:_invalid()
            if cost or hold:
                try:point_value = Decimal(str(unit))
                except (InvalidOperation, TypeError, ValueError):_invalid()
                if not point_value.is_finite() or point_value <= 0:_invalid()
            else:point_value = Decimal('0')
            row = result.setdefault(budget_id or key_id, {'spent': Decimal('0'), 'reserved': Decimal('0')})
            with localcontext() as ctx:
                ctx.prec = 64
                row['spent'] += cost * point_value
                row['reserved'] += hold * point_value
        return result
    unit = ExactNumeric(KeyTextTransform('point_value_cny', KeyTextTransform('policy', 'task__pricing_snapshot')))
    billable = Q(task__cost_point__gt=0) | Q(task__status__in=ACTIVE, task__quoted_point__gt=0)
    hold = Case(When(task__status__in=ACTIVE,
        then=Greatest(F('task__quoted_point')-F('task__cost_point'), Value(0))), default=Value(0), output_field=BigIntegerField())
    rows = query.annotate(_group=Coalesce('key__budget_id', 'key_id', output_field=UUIDField()), _unit=unit).values('_group').annotate(
        spent=Sum(ExpressionWrapper(F('task__cost_point')*F('_unit'), output_field=MONEY)),
        reserved=Sum(ExpressionWrapper(hold*F('_unit'), output_field=MONEY)),
        invalid=Count('id', filter=(billable & (Q(_unit__isnull=True) | Q(_unit__lte=0))) |
            Q(task__cost_point__lt=0) | Q(task__quoted_point__lt=0)),
    )
    result = {}
    for row in rows:
        if row['invalid']:_invalid()
        spent, reserved = row['spent'] or Decimal('0'), row['reserved'] or Decimal('0')
        text(spent);text(reserved)
        result[row['_group']] = {'spent': spent, 'reserved': reserved}
    return result


def application_totals(app_id):
    return totals(OpenGeneration.objects.filter(application_id=app_id))


def key_totals(key):
    from .key_spend_totals import for_key
    result = for_key(key)
    if result is not None:
        return result
    query = OpenGeneration.objects.filter(application_id=key.application_id)
    return totals(query.filter(key__budget_id=key.budget_id) if key.budget_id else query.filter(key_id=key.id))


def info(key, usage=None):
    if key.budget_id and key.budget.application_id != key.application_id:_invalid()
    amounts = (key_totals(key) if usage is None else usage).get(key.budget_id or key.pk, {})
    spent, reserved = amounts.get('spent', Decimal('0')), amounts.get('reserved', Decimal('0'))
    limit = key.budget.spend_limit_cny if key.budget_id else None
    return {'spend_limit_cny': text(limit), 'spent_cny': text(spent), 'reserved_cny': text(reserved),
        'remaining_cny': text(max(exact_sum(limit, spent.copy_negate(), reserved.copy_negate()), Decimal('0'))) if limit is not None else None,
        'budget_currency': 'CNY'}


def ensure_family(key):
    if not key.budget_id:
        key.budget = OpenApiKeyBudget.objects.create(application_id=key.application_id)
        key.save(update_fields=['budget'])
    return key.budget


def check_limit(key, *, amount=None):
    data = info(key)
    limit = key.budget.spend_limit_cny if amount is None and key.budget_id else amount
    if limit is not None and exact_sum(Decimal(data['spent_cny']), Decimal(data['reserved_cny'])) > limit:
        raise OpenError(402, 'key_spend_limit_exceeded', '此 API Key 的可用消费额度不足', details={**data, 'spend_limit_cny': text(limit)})


def require_bounded_pending_tasks(key):
    query = OpenGeneration.objects.filter(application_id=key.application_id, task__status__in=ACTIVE)
    query = query.filter(key__budget_id=key.budget_id) if key.budget_id else query.filter(key_id=key.id)
    policies = query.values_list('task__pricing_snapshot__policy__settlement_overage_policy', flat=True)
    if any(policy not in (None, 'cap_at_quote') for policy in policies):
        raise OpenError(409, 'key_limit_pending_overage', '在途任务允许超出报价结算，请待任务完成后设置消费上限')


def enforce(caller, *, task):
    if caller.key_id is None:return
    # The provisional link and wallet hold are still inside the owner-locked
    # transaction. Any rejection rolls them back before outbox publication.
    key = OpenApiKey.objects.select_related('budget').filter(
        pk=caller.key_id, application_id=caller.app_id, active=True).first()
    if key is None:
        raise OpenError(401, 'invalid_api_key', 'API Key 无效或已停用')
    if key.budget_id and key.budget.spend_limit_cny is not None:
        # A hard key ceiling overrides the global optional charge-extra policy
        # for this newly accepted task; previously accepted snapshots stay intact.
        snapshot = deepcopy(task.pricing_snapshot)
        if not isinstance(snapshot.get('policy'), dict):_invalid()
        snapshot['policy']['settlement_overage_policy'] = 'cap_at_quote'
        task.pricing_snapshot = snapshot
        task.save(update_fields=['pricing_snapshot'])
        check_limit(key)
