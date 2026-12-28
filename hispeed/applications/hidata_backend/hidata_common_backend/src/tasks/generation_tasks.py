from celery.utils.log import get_task_logger

from applications.hidata_backend.hidata_common_backend.src.config.celery_app import (
    celery_app,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (
    GenerateService,
)

task_logger = get_task_logger(__name__)


@celery_app.task(
    name="hidata.generation.execute",
    bind=True,
    ignore_result=True,
)
def execute_generation_task(self, task_pk: int) -> None:
    """
    执行AI生成任务。

    Redis消息只保存任务ID，
    任务参数、执行状态和生成结果统一从PostgreSQL读取。
    """
    if isinstance(task_pk, bool) or not isinstance(task_pk, int) or task_pk <= 0:
        raise ValueError("task_pk必须是大于0的整数")

    GenerateService.execute_task(task_pk=task_pk, celery_task_id=self.request.id)


@celery_app.task(
    name="hidata.generation.recover_dispatch",
    ignore_result=True,
)
def recover_generation_dispatch_tasks() -> None:
    """
    恢复未成功投递到Broker的生成任务。

    该任务由Celery Beat周期触发，
    只负责调用服务层恢复逻辑。
    """
    result = GenerateService.recover_dispatch_tasks()

    task_logger.info(
        (
            "生成任务投递恢复完成，"
            "candidate_count=%s，"
            "published_count=%s，"
            "skipped_count=%s，"
            "failed_count=%s"
        ),
        result["candidate_count"],
        result["published_count"],
        result["skipped_count"],
        result["failed_count"],
    )
