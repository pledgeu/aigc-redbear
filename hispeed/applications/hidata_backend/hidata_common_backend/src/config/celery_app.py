import logging

from celery import Celery
from celery.signals import (
    after_setup_logger,
    task_postrun,
    task_prerun,
    worker_process_init,
)
from django.db import (
    close_old_connections,
    connections,
)
from kombu import Queue

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)

# Celery加载生成任务模块之前，必须先初始化Django。
setup_django()

queue_name = (settings.CELERY_TASK_DEFAULT_QUEUE or "").strip()

maintenance_queue_name = (settings.CELERY_MAINTENANCE_QUEUE or "").strip()
webhook_queue_name = (settings.OPEN_PLATFORM_WEBHOOK_QUEUE or "open_webhooks").strip()

if not queue_name:
    raise RuntimeError("Celery默认队列名称不能为空")

if not maintenance_queue_name:
    raise RuntimeError("Celery维护队列名称不能为空")

if maintenance_queue_name == queue_name:
    raise RuntimeError("Celery生成队列和维护队列不能相同")

if not webhook_queue_name or webhook_queue_name in (queue_name, maintenance_queue_name):
    raise RuntimeError("Webhook 需要独立的投递队列")

try:
    dispatch_recovery_interval = int(settings.CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS)

except (
    TypeError,
    ValueError,
) as exc:
    raise RuntimeError("Celery投递恢复周期配置格式不正确") from exc

if dispatch_recovery_interval < 10 or dispatch_recovery_interval > 3600:
    raise RuntimeError("Celery投递恢复周期必须在10到3600秒之间")

visibility_timeout = int(settings.CELERY_BROKER_VISIBILITY_TIMEOUT)
soft_time_limit = int(settings.CELERY_TASK_SOFT_TIME_LIMIT)
time_limit = int(settings.CELERY_TASK_TIME_LIMIT)
worker_prefetch_multiplier = int(settings.CELERY_WORKER_PREFETCH_MULTIPLIER)

celery_app = Celery(
    "hidata_common_backend",
    broker=settings.CELERY_BROKER_URL,
    include=[
        "applications.hidata_backend.hidata_common_backend.src.tasks.membership_tasks",
        (
            "applications.hidata_backend."
            "hidata_common_backend.src.tasks."
            "generation_tasks"
        ),
        "applications.hidata_backend.hidata_common_backend.src.tasks.provider_balance_tasks",
        "applications.hidata_backend.hidata_common_backend.src.tasks.open_webhook_tasks",
    ],
)

celery_app.conf.update(
    # 不使用Celery Result Backend。
    # 生成任务状态和结果统一保存在PostgreSQL中。
    result_backend=None,
    task_ignore_result=True,
    task_store_errors_even_if_ignored=False,
    # 只允许JSON消息，禁止使用pickle。
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    # 后端统一使用UTC。
    timezone="UTC",
    enable_utc=True,
    # 显式声明默认队列，禁止拼写错误时自动创建新队列。
    task_default_queue=queue_name,
    task_default_routing_key=queue_name,
    task_queues=(
        Queue(
            name=queue_name,
            routing_key=queue_name,
        ),
        Queue(
            name=maintenance_queue_name,
            routing_key=maintenance_queue_name,
        ),
        Queue(name=webhook_queue_name, routing_key=webhook_queue_name),
    ),
    task_create_missing_queues=False,
    # 显式配置任务路由。
    task_routes={
        "hidata.open_webhook.sweep": {"queue": maintenance_queue_name, "routing_key": maintenance_queue_name},
        "hidata.open_webhook.deliver": {"queue": webhook_queue_name, "routing_key": webhook_queue_name},
        "hidata.billing.refresh_memberships": {
            "queue": maintenance_queue_name,
            "routing_key": maintenance_queue_name,
        },
        "hidata.generation.execute": {
            "queue": queue_name,
            "routing_key": queue_name,
        },
        "hidata.generation.recover_dispatch": {
            "queue": maintenance_queue_name,
            "routing_key": maintenance_queue_name,
        },
        "hidata.ops.settle_provider_balances": {
            "queue": maintenance_queue_name,
            "routing_key": maintenance_queue_name,
        },
    },
    # Celery Beat周期扫描未成功投递的生成任务。
    beat_schedule={
        # Refill the bounded application delivery window without repeatedly
        # scanning per-task Seedance callbacks or changing their retry schedule.
        "deliver-application-webhooks": {
            "task": "hidata.open_webhook.sweep",
            "schedule": 2.0,
            "options": {"queue": maintenance_queue_name, "routing_key": maintenance_queue_name, "expires": 4,
                        "headers": {"hispeed_application_only": True}},
        },
        "deliver-open-webhooks": {
            "task": "hidata.open_webhook.sweep",
            "schedule": 15.0,
            "options": {"queue": maintenance_queue_name, "routing_key": maintenance_queue_name, "expires": 30},
        },
        "refresh-membership-benefits": {
            "task": "hidata.billing.refresh_memberships",
            "schedule": 300.0,
            "options": {
                "queue": maintenance_queue_name,
                "routing_key": maintenance_queue_name,
                "expires": 600,
            },
        },
        "recover-generation-dispatch": {
            "task": ("hidata.generation.recover_dispatch"),
            "schedule": (dispatch_recovery_interval),
            "options": {
                "queue": maintenance_queue_name,
                "routing_key": (maintenance_queue_name),
                # 旧的周期任务最多保留两个周期，
                # 防止维护Worker停机后堆积大量重复扫描。
                "expires": (dispatch_recovery_interval * 2),
            },
        },
        "settle-provider-balances": {
            "task": "hidata.ops.settle_provider_balances",
            "schedule": 300.0,
            "options": {
                "queue": maintenance_queue_name,
                "routing_key": maintenance_queue_name,
                "expires": 600,
            },
        },
    },
    # 消息持久化。
    task_default_delivery_mode=2,
    # 任务执行完成后再确认。
    task_acks_late=True,
    task_acks_on_failure_or_timeout=True,
    # Worker子进程意外退出时，将未确认任务重新放回队列。
    task_reject_on_worker_lost=True,
    # Broker连接中断时，终止无法安全确认的长任务。
    worker_cancel_long_running_tasks_on_connection_loss=True,
    # 长耗时AI任务每个进程只预取一个。
    worker_prefetch_multiplier=worker_prefetch_multiplier,
    # 任务软硬超时。
    task_soft_time_limit=soft_time_limit,
    task_time_limit=time_limit,
    # Worker启动时Redis暂不可用则持续重连。
    broker_connection_retry=True,
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=None,
    # Redis未确认消息的隐藏时间。
    broker_transport_options={
        "visibility_timeout": visibility_timeout,
    },
    # 发布消息时发生短暂网络异常，自动有限重试。
    task_publish_retry=True,
    task_publish_retry_policy={
        "max_retries": 3,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 1,
    },
    # 不接管项目现有日志体系。
    worker_hijack_root_logger=False,
)


@after_setup_logger.connect
def configure_worker_metrics(**_: object) -> None:
    """Keep metric records machine-readable without changing Celery's own logs."""
    from ..utils import inference_metrics
    from applications.shared.observability.logging_config import JsonLogFormatter

    logger = inference_metrics.LOG
    if not inference_metrics.enabled() or logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    logger.addHandler(handler)
    logger.propagate = False


@worker_process_init.connect
def initialize_worker_process(**_: object) -> None:
    """
    Celery创建Worker子进程后，初始化Django并关闭继承的数据库连接。
    """
    setup_django()
    connections.close_all()


@task_prerun.connect
def prepare_task_database_connection(**_: object) -> None:
    """
    每个任务开始前清理失效或过期的数据库连接。
    """
    close_old_connections()


@task_postrun.connect
def cleanup_task_database_connection(**_: object) -> None:
    """
    每个任务结束后关闭当前Worker进程使用的数据库连接。
    """
    connections.close_all()
