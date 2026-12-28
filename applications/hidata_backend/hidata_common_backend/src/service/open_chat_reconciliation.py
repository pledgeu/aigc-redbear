"""Audited operator resolution of interrupted chats with confirmed supplier receipts."""
from decimal import Decimal
import hashlib
import json
from typing import Literal

from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..config.django_config import django_db_connection
from ..model.open_platform_model import OpenGeneration
from ..model.generation_model import GenerateTask
from ..model.system_model import OperationLog
from ..model.users_model import User
from ..utils.admin_access import can_access_admin
from .generation_service import GenerateService
from .pricing_service import PricingService
from . import open_platform_service as native
from .open_chat_task_contract import NUMBER_FIELD, JOB_FIELD, JOB_KEY, number, job as task_job, set_job


class Resolution(BaseModel):
    model_config = ConfigDict(extra='forbid')
    resolution: Literal['refund', 'charge']
    supplier_cost_cny: Decimal = Field(ge=0, max_digits=18, decimal_places=8, allow_inf_nan=False)
    receipt_id: str = Field(min_length=8, max_length=200)
    reason: str = Field(min_length=10, max_length=1000)

    @model_validator(mode='after')
    def check_amount(self):
        if (self.resolution == 'refund') != (self.supplier_cost_cny == 0):
            raise ValueError('Refund requires a confirmed zero cost; charge requires a positive receipt')
        return self


@django_db_connection
@transaction.atomic
def resolve(admin_id, task_id, body):
    admin = User.objects.filter(pk=admin_id).first()
    if not can_access_admin(admin):
        raise native.OpenError(403, 'forbidden', '仅管理员可处理聊天核账')
    owner_id = GenerateTask.objects.filter(**{NUMBER_FIELD: task_id}).values_list('user_id', flat=True).first()
    if owner_id is None:
        raise native.missing()
    User.objects.select_for_update().get(pk=owner_id)
    task = GenerateTask.objects.select_for_update().filter(**{NUMBER_FIELD: task_id}).first()
    link = OpenGeneration.objects.select_for_update().filter(task=task).first() if task else None
    if not link or not (task.params or {}).get('messages'):
        raise native.missing()
    fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode='json'), sort_keys=True).encode()).hexdigest()
    prior = (link.snapshot or {}).get('chat_reconciliation')
    if prior:
        if prior['fingerprint'] != fingerprint:
            raise native.OpenError(409, 'reconciliation_conflict', '该任务已有不同的核账记录')
        return {'task_id': task_id, 'status': task.status, 'charged_points': task.cost_point}
    job = task_job(task)
    if task.status != 'pending' or not (job.get('reconciliation_manual_required') or job.get('phase') == 'unknown'):
        raise native.OpenError(409, 'reconciliation_not_required', '仅可处理已停止执行且需要人工核账的聊天任务')
    # The normal account lock and settlement methods still own every point movement.
    result = PricingService.calculate_settlement(pricing_snapshot=task.pricing_snapshot,
        usage={'usage': {'provider_cost_cny': str(body.supplier_cost_cny), 'generation_calls': 1}})
    charged = GenerateService._settle_points(task=task, calculated_point=result.point)
    snapshot = result.pricing_snapshot
    snapshot['settlement_result']['cost_source'] = 'manual_supplier_receipt'
    snapshot['settlement_result']['reconciliation_receipt_id'] = body.receipt_id
    snapshot['settlement_result'].update(quoted_point=task.quoted_point, calculated_point=result.point,
                                          charged_point=charged, capped_at_quote=charged < result.point)
    task.cost_point, task.pricing_snapshot = charged, snapshot
    task.status, task.finished_at = 'failed', timezone.now()
    task.error_code = 'CHAT_INTERRUPTED_BILLED' if charged else 'CHAT_INTERRUPTED_REFUNDED'
    task.error_message = '聊天流已中断，已按供应商确认回执核账'
    set_job(task, {**job, 'phase': 'rejected', 'reconciliation_required': False, 'reconciliation_manual_required': False})
    task.save(update_fields=['cost_point', 'pricing_snapshot', 'status', 'finished_at', 'error_code',
                             'error_message', JOB_FIELD])
    decision = {'fingerprint': fingerprint, 'resolution': body.resolution, 'admin_id': admin_id,
                'supplier_cost_cny': str(body.supplier_cost_cny), 'receipt_id': body.receipt_id,
                'reason': body.reason, 'resolved_at': timezone.now().isoformat()}
    link.snapshot = {**link.snapshot, 'chat_reconciliation': decision}
    link.save(update_fields=['snapshot'])
    OperationLog.objects.create(user_id=admin_id, username=admin.account, action='open_platform.chat_reconcile',
        resource_type='generation', resource_id=task_id, description=body.reason, metadata=decision)
    # Existing webhook sweeps observe the committed failed terminal state.
    return {'task_id': task_id, 'status': task.status, 'charged_points': charged}


@django_db_connection
def pending(limit=50):
    from django.db.models import Q
    query = OpenGeneration.objects.select_related('task').filter(task__status='pending',
        task__params__messages__isnull=False).filter(
        Q(**{f'task__{JOB_FIELD}__{JOB_KEY}__phase': 'unknown'})
        | Q(**{f'task__{JOB_FIELD}__{JOB_KEY}__reconciliation_manual_required': True}))
    return [{'task_id': number(row.task), 'model': row.public_model, 'user_id': row.task.user_id,
             'quoted_points': row.task.quoted_point, 'created_at': row.task.created_at.isoformat(),
             'supplier_request_id': row.snapshot.get('chat_supplier_request_id')}
            for row in query.order_by('created_at')[:limit]]
