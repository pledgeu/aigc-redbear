from datetime import datetime
from typing import Any

from django.db import connection
from django.db.models import (
    Case,
    F,
    Q,
    QuerySet,
    Sum,
    Value,
    When,
)
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce
from django.utils import timezone
from loguru import logger
from applications.hidata_backend.hidata_common_backend.src.utils.provider_execution import ProviderExecutionLost

# Celery starts without importing FastAPI's controllers. Register both FK
# targets before a cold worker loads GenerateTask with select_related().
from applications.hidata_backend.hidata_common_backend.src.model import (
    ai_model,
    users_model,
)

from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)


class GenerationMapper:
    """
    生成任务数据访问层
    """

    ACTIVE_TASK_STATUSES = (
        "pending",
        "processing",
    )
    AUTOMATIC_EXECUTION_ALLOWED = (
        Q(result_summary___provider_job__reconciliation_manual_required__isnull=True)
        | Q(result_summary___provider_job__reconciliation_manual_required=False)
    )

    @staticmethod
    def create_task(task: GenerateTask) -> GenerateTask:
        """
        创建生成任务
        """
        task.save()

        return task

    @staticmethod
    def count_user_active_tasks(user_id: int) -> int:
        """
        统计用户当前占用并发额度的任务数。

        pending表示等待执行，
        processing表示正在执行。
        """
        return GenerateTask.objects.filter(
            user_id=user_id, status__in=(GenerationMapper.ACTIVE_TASK_STATUSES)
        ).count()

    @staticmethod
    def count_user_submitted_tasks(
        user_id: int, period_start: datetime, period_end: datetime
    ) -> int:
        """
        统计用户指定时间区间内提交的任务数。

        使用左闭右开区间：
        period_start <= submitted_at < period_end。
        失败和取消的任务也计入每日提交额度，
        防止通过反复取消或失败绕过限制。
        """
        if period_start >= period_end:
            raise ValueError("任务统计时间区间不正确")

        return GenerateTask.objects.filter(
            user_id=user_id,
            submitted_at__gte=(period_start),
            submitted_at__lt=(period_end),
        ).count()

    @staticmethod
    def get_user_task_by_idempotency_key(
        user_id: int, idempotency_key: str
    ) -> GenerateTask | None:
        """
        根据用户ID和幂等键查询生成任务。

        用于重复提交时返回第一次创建的任务。
        同时加载模型、服务商和任务输出，
        保证可以直接组装任务详情响应。
        """
        return (
            GenerateTask.objects.select_related("model", "model__provider")
            .prefetch_related("outputs__file")
            .filter(user_id=user_id, idempotency_key=idempotency_key)
            .first()
        )

    @staticmethod
    def get_task_by_id(task_pk: int):
        """
        根据任务ID查询任务

        仅供服务内部使用。
        """
        return (
            GenerateTask.objects.select_related("model", "model__provider")
            .filter(id=task_pk)
            .first()
        )

    @staticmethod
    def get_user_task_by_id(user_id: int, task_pk: int):
        """
        根据任务ID查询当前用户任务

        同时匹配user_id，防止越权访问。
        """
        return (
            GenerateTask.objects.select_related("model", "model__provider")
            .prefetch_related("outputs__file")
            .filter(id=task_pk, user_id=user_id)
            .first()
        )

    @staticmethod
    def get_user_task_by_task_id(user_id: int, task_id: str):
        """
        根据任务编号查询当前用户任务
        """
        return (
            GenerateTask.objects.select_related("model", "model__provider")
            .prefetch_related("outputs__file")
            .filter(task_id=task_id, user_id=user_id)
            .first()
        )

    @staticmethod
    def get_task_by_provider_task_id(provider_task_id: str):
        """
        根据第三方任务ID查询生成任务

        用于异步回调或轮询第三方任务状态。
        """
        return (
            GenerateTask.objects.select_related("model", "model__provider")
            .filter(provider_task_id=provider_task_id)
            .first()
        )

    @staticmethod
    def _build_user_task_queryset(
        user_id: int,
        status: str | None = None,
        task_type: str | None = None,
        model_code: str | None = None,
    ) -> QuerySet:
        """
        构建用户任务查询条件
        """
        queryset = GenerateTask.objects.filter(user_id=user_id)

        if status:
            queryset = queryset.filter(status=status)

        if task_type:
            queryset = queryset.filter(task_type=task_type)

        if model_code:
            queryset = queryset.filter(model__code=model_code)

        return queryset

    @staticmethod
    def list_user_tasks(
        user_id: int,
        status: str | None = None,
        task_type: str | None = None,
        model_code: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ):
        """
        分页查询当前用户生成任务
        """
        queryset = GenerationMapper._build_user_task_queryset(
            user_id=user_id, status=status, task_type=task_type, model_code=model_code
        )

        # Keep in sync with the list presenter. Do not deserialize provider
        # configuration or full execution snapshots for every history row.
        return (
            queryset.select_related("model")
            .only(
                "id", "task_id",
                "model_id", "model__code", "model__name",
                "task_type", "status", "progress", "title", "prompt",
                "quoted_point", "cost_point", "error_message",
                "submitted_at", "finished_at", "created_at",
            )
            .order_by("-created_at", "-id")[offset : offset + limit]
        )

    @staticmethod
    def count_user_tasks(
        user_id: int,
        status: str | None = None,
        task_type: str | None = None,
        model_code: str | None = None,
    ) -> int:
        """
        查询当前用户生成任务总数
        """
        queryset = GenerationMapper._build_user_task_queryset(
            user_id=user_id, status=status, task_type=task_type, model_code=model_code
        )

        return queryset.count()

    @staticmethod
    def list_user_tasks_for_billing_audit(user_id: int, limit: int):
        """只读查询用户最近的生成任务，用于积分账本审计。"""
        if limit <= 0:
            return []

        return list(
            GenerateTask.objects.filter(user_id=user_id).order_by(
                "-submitted_at", "-id"
            )[:limit]
        )

    @staticmethod
    def sum_user_active_quoted_points(user_id: int) -> int:
        """汇总应仍处于冻结状态的生成任务报价积分。"""
        result = GenerateTask.objects.filter(
            user_id=user_id,
            status__in=GenerationMapper.ACTIVE_TASK_STATUSES,
        ).aggregate(total=Sum("quoted_point"))
        return int(result["total"] or 0)

    @staticmethod
    def get_dispatch_state(task_pk: int):
        # A broker message contains just the task ID. Do not hydrate provider
        # credentials, the prompt or a potentially large completed result.
        return GenerateTask.objects.only(
            "id", "status", "started_at", "updated_at", "dispatch_attempts", "last_dispatch_at",
        ).annotate(
            manual_review=F("result_summary___provider_job__reconciliation_manual_required"),
            next_poll_at=F("result_summary___provider_job__next_poll_at"),
        ).filter(pk=task_pk).first()

    @staticmethod
    def _dispatch_target(task: GenerateTask):
        # A delayed broker receipt must not overwrite another publication or
        # the new pending state written when a worker defers the next poll.
        target = GenerateTask.objects.filter(
            pk=task.pk, dispatch_attempts=task.dispatch_attempts, last_dispatch_at=task.last_dispatch_at,
        ).filter(
            ~Q(status="pending") | Q(started_at=task.started_at)
        )
        if connection.vendor == "postgresql":
            # A fast worker can already own this row during media transfer
            # and settlement. Lock and update in one statement, never wait
            # for that transaction or hold a lock across broker I/O.
            table = connection.ops.quote_name(GenerateTask._meta.db_table)
            target = target.filter(pk=RawSQL(
                f"SELECT id FROM {table} WHERE id = %s FOR UPDATE SKIP LOCKED", [task.pk],
            ))
        return target

    @staticmethod
    def reserve_recovery(task: GenerateTask, retry_before: datetime) -> bool:
        """Fence overlapping scans without extending the execution heartbeat."""
        if task.last_dispatch_at is not None and task.last_dispatch_at > retry_before:
            return False
        now = timezone.now()
        # A crash between this short reservation and the broker send becomes
        # eligible again after the existing dispatch grace period.
        changed = GenerationMapper._dispatch_target(task).filter(
            status=task.status, started_at=task.started_at, updated_at=task.updated_at,
        ).update(last_dispatch_at=now)
        if changed:
            task.last_dispatch_at = now
        return bool(changed)

    @staticmethod
    def mark_dispatch_success(task: GenerateTask, celery_task_id: str) -> int:
        """Record a publication if the receipt is still current and the row is free."""
        now = timezone.now()

        return GenerationMapper._dispatch_target(task).update(
            dispatch_status="published",
            dispatch_attempts=F("dispatch_attempts") + 1,
            last_dispatch_at=now,
            last_celery_task_id=celery_task_id,
            dispatch_error=None,
        )

    @staticmethod
    def mark_dispatch_failure(task: GenerateTask, error_message: str) -> int:
        """
        记录生成任务消息投递失败。

        只修改仍处于pending状态的任务。
        如果消息发布结果存在不确定性，
        但Worker已经成功领取任务，
        则不能再将投递状态覆盖为failed。

        错误信息最多保存2000个字符，
        避免异常堆栈无限写入数据库。
        """
        now = timezone.now()

        return GenerationMapper._dispatch_target(task).filter(status="pending").update(
            dispatch_status="failed",
            dispatch_attempts=F("dispatch_attempts") + 1,
            last_dispatch_at=now,
            dispatch_error=(error_message[:2000]),
        )

    @staticmethod
    def list_dispatch_recovery_task_ids(
        retry_before: datetime, limit: int
    ) -> list[int]:
        """
        查询需要重新投递的生成任务ID。

        仅扫描超过投递宽限时间且已到轮询时间的 pending 任务。
        同时覆盖未投递、投递失败和已投递但仍未领取的任务。
        """
        if limit <= 0:
            return []

        return list(
            GenerateTask.objects.filter(status="pending", dispatch_status__in=("pending", "published", "failed"))
            .filter(GenerationMapper.AUTOMATIC_EXECUTION_ALLOWED)
            .filter(
                Q(result_summary___provider_job__next_poll_at__isnull=True)
                | Q(result_summary___provider_job__next_poll_at__lte=timezone.now().timestamp())
            )
            .filter(
                Q(last_dispatch_at__lte=retry_before)
                | Q(last_dispatch_at__isnull=True, submitted_at__lte=retry_before)
                | Q(provider_task_id__isnull=False, last_dispatch_at__isnull=True, updated_at__lte=retry_before)
            )
            # Rotate previously published work behind older outstanding
            # attempts, even when one recovery cycle exceeds the grace period.
            .order_by(Coalesce("last_dispatch_at", "submitted_at"), "id")
            .values_list("id", flat=True)[:limit]
        )

    @staticmethod
    def list_provider_recovery_task_ids(
        stale_before: datetime, limit: int, *, retry_before: datetime | None = None
    ) -> list[int]:
        # A successful recovery publish does not update the worker lease.
        # Wait one dispatch grace period before publishing the same ID again.
        due = Q()
        if retry_before is not None:
            due = (Q(last_dispatch_at__isnull=True) | Q(last_dispatch_at__lte=retry_before)) & (
                Q(result_summary___provider_job__next_poll_at__isnull=True)
                | Q(result_summary___provider_job__next_poll_at__lte=timezone.now().timestamp())
            )
        return list(
            GenerateTask.objects.filter(
                status="processing",
                updated_at__lte=stale_before,
            )
            .filter(due)
            .filter(GenerationMapper.AUTOMATIC_EXECUTION_ALLOWED)
            .order_by(Coalesce("last_dispatch_at", "updated_at"), "id")
            .values_list("id", flat=True)[:limit]
        )

    @staticmethod
    def oldest_recovery_head(pending: int, stale: int) -> list[int]:
        # With only one slot, always taking the stale queue first could
        # starve an unpublished request indefinitely. Compare just two rows.
        return list(GenerateTask.objects.filter(pk__in=(pending, stale))
                    .order_by(Coalesce("last_dispatch_at", "submitted_at"), "id")
                    .values_list("id", flat=True)[:1])

    @staticmethod
    def claim_task_for_execution(
        task_pk: int,
        stale_before: datetime,
        *,
        claim_started_at: datetime | None = None,
        celery_task_id: str | None = None,
    ) -> int:
        """
        原子领取等待执行或已经失效的生成任务。

        可以领取以下任务：
        1. 状态为pending的正常待执行任务；
        2. 状态为processing，但超过失效时间的异常任务。

        返回受影响的记录数量：
        1表示领取成功；
        0表示任务不存在、已经完成，或者正在被其他Worker执行。
        """
        now = claim_started_at or timezone.now()
        receipt = {}
        if celery_task_id and len(celery_task_id) <= 64:
            # A worker can claim the job before the producer records the
            # broker acknowledgement. Fill the first receipt atomically with
            # the claim. The producer's attempt/timestamp guard then no-ops.
            missing = Q(last_celery_task_id__isnull=True)
            receipt = {
                "dispatch_status": Case(When(missing, then=Value("published")), default=F("dispatch_status")),
                "dispatch_attempts": F("dispatch_attempts") + Case(When(missing, then=Value(1)), default=Value(0)),
                "last_celery_task_id": Coalesce("last_celery_task_id", Value(celery_task_id)),
                "last_dispatch_at": Case(When(missing, then=Value(now)), default=F("last_dispatch_at")),
                "dispatch_error": Case(When(missing, then=Value(None)), default=F("dispatch_error")),
            }

        return (
            GenerateTask.objects.filter(id=task_pk)
            .filter(GenerationMapper.AUTOMATIC_EXECUTION_ALLOWED)
            .filter(
                Q(result_summary___provider_job__next_poll_at__isnull=True)
                | Q(result_summary___provider_job__next_poll_at__lte=now.timestamp())
            )
            .filter(
                Q(status="pending")
                | Q(status="processing", updated_at__lte=stale_before)
            )
            .update(
                status="processing",
                progress=1,
                error_code=None,
                error_message=None,
                started_at=now,
                finished_at=None,
                updated_at=now,
                **receipt,
            )
        )

    @staticmethod
    def save_provider_job(
        task_pk: int,
        job: dict,
        *,
        defer: bool = False,
        unknown: bool = False,
        expected_started_at: datetime | None = None,
        open_timing: dict | None = None,
    ) -> int:
        values = {
            "result_summary": {"_provider_job": job},
            "updated_at": timezone.now(),
            # A route change must never leave the previous provider's ID behind.
            "provider_task_id": job.get("provider_task_id") or None,
        }
        if open_timing is not None:
            values["result_summary"]["_open_timing"] = open_timing
        if defer:
            values.update(status="pending", dispatch_status="pending", progress=5)
        if unknown:
            values.update(
                error_code="PROVIDER_SUBMISSION_UNKNOWN",
                error_message="供应商提交结果待核对，未自动重复提交",
            )
        if job.get("reconciliation_required"):
            values.update(
                error_code="PROVIDER_RECONCILIATION_REQUIRED",
                error_message=("供应商提交结果无法确认，需要人工核对，冻结积分保留；请联系支持并提供任务编号，核对前勿重新提交"
                               if job.get("reconciliation_manual_required") else
                               "供应商任务已受理，结果仍待核对，冻结积分保留；确认完成后结算，确认失败后退款"),
            )
        claim = (
            {"started_at": expected_started_at}
            if expected_started_at is not None
            else {}
        )
        affected = GenerateTask.objects.filter(
            id=task_pk, status="processing", **claim
        ).update(**values)
        if affected != 1:
            raise ProviderExecutionLost("任务执行权已变更，停止保存供应商状态")
        return affected

    @staticmethod
    def lock_execution_claim(task_pk: int, started_at: datetime) -> bool:
        """Fence stale workers before any settlement/refund transaction."""
        return (
            GenerateTask.objects.select_for_update()
            .filter(id=task_pk, status="processing", started_at=started_at)
            .exists()
        )

    @staticmethod
    def set_provider_task_id(task_pk: int, provider_task_id: str) -> int:
        """
        保存第三方服务商任务ID

        只允许修改pending或processing任务。
        """
        return GenerateTask.objects.filter(
            id=task_pk,
            status__in=[
                "pending",
                "processing",
            ],
        ).update(provider_task_id=provider_task_id, updated_at=timezone.now())

    @staticmethod
    def update_task_progress(task_pk: int, progress: int) -> int:
        """
        更新处理中任务的进度

        progress应由服务层限制在1到99之间。
        """
        return GenerateTask.objects.filter(id=task_pk, status="processing").update(
            progress=progress, updated_at=timezone.now()
        )

    @staticmethod
    def mark_task_success(
        task_pk: int,
        result_summary: dict[str, Any],
        cost_point: int,
        pricing_snapshot: dict[str, Any],
        expected_started_at: datetime | None = None,
    ) -> int:
        """
        将任务标记为成功，并保存最终结算结果
        """
        now = timezone.now()

        claim = {"started_at": expected_started_at} if expected_started_at is not None else {}
        affected = GenerateTask.objects.filter(
            id=task_pk,
            status="processing",
            **claim,
        ).update(
            status="success",
            progress=100,
            result_summary=result_summary,
            cost_point=cost_point,
            pricing_snapshot=pricing_snapshot,
            error_code=None,
            error_message=None,
            finished_at=now,
            updated_at=now,
        )
        if affected != 1:
            logger.warning("Task success rejected: task_pk={}, execution claim changed or task ended", task_pk)
        return affected

    @staticmethod
    def mark_task_failed(
        task_pk: int, error_code: str | None, error_message: str
    ) -> int:
        """
        将任务标记为失败
        """
        now = timezone.now()

        return GenerateTask.objects.filter(
            id=task_pk,
            status__in=[
                "pending",
                "processing",
            ],
        ).update(
            status="failed",
            error_code=error_code,
            error_message=error_message,
            finished_at=now,
            updated_at=now,
        )

    @staticmethod
    def mark_task_cancelled(user_id: int, task_pk: int) -> int:
        """
        取消当前用户尚未开始处理的任务

        只允许取消尚未提交供应商的pending任务，必须在事务中调用。
        """
        now = timezone.now()

        task = GenerateTask.objects.select_for_update().filter(
            id=task_pk, user_id=user_id, status="pending"
        ).first()
        if task is None:
            return 0
        # Polling returns accepted asynchronous jobs to pending. That is a queue
        # state, not permission to refund a supplier request that is still running.
        summary = task.result_summary or {}
        if not isinstance(summary, dict):
            return 0
        job = summary.get("_provider_job", {})
        if not isinstance(job, dict):
            return 0
        if (task.provider_task_id or job.get("provider_task_id")
                or "result" in job or job.get("phase") not in {None, "ready"}):
            return 0
        return GenerateTask.objects.filter(
            id=task_pk, user_id=user_id, status="pending"
        ).update(status="cancelled", finished_at=now, updated_at=now)

    @staticmethod
    def create_task_output(output: GenerateTaskOutput) -> GenerateTaskOutput:
        """
        创建生成任务输出记录
        """
        output.save()

        return output

    @staticmethod
    def list_task_outputs(task_pk: int, user_id: int):
        """
        查询当前用户任务的输出结果
        """
        return (
            GenerateTaskOutput.objects.select_related("file")
            .filter(task_id=task_pk, user_id=user_id)
            .order_by("sort_order", "id")
        )

    @staticmethod
    def delete_task_outputs(task_pk: int, user_id: int) -> int:
        """
        删除指定任务已经创建的输出记录

        用于任务执行失败后的补偿清理。
        同时匹配user_id，防止误删其他用户数据。
        """
        deleted_count, _ = GenerateTaskOutput.objects.filter(
            task_id=task_pk, user_id=user_id
        ).delete()

        return deleted_count
