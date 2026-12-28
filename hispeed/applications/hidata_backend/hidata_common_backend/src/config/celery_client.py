from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)


class CeleryClientError(RuntimeError):
    """
    Celery消息发布异常。
    """


class CeleryClient:
    """
    Celery消息发布客户端。
    """

    GENERATION_TASK_NAME = "hidata.generation.execute"

    @staticmethod
    def _load_celery_app():
        try:
            from applications.hidata_backend.hidata_common_backend.src.config.celery_app import (
                celery_app,
            )
        except ModuleNotFoundError as exc:
            raise CeleryClientError(
                "Celery Python依赖未安装，无法投递生成任务"
            ) from exc

        return celery_app

    @staticmethod
    def _validate_task_pk(task_pk: int) -> None:
        """
        校验生成任务ID。
        """
        if isinstance(task_pk, bool) or not isinstance(task_pk, int) or task_pk <= 0:
            raise ValueError("task_pk必须是大于0的整数")

    def publish_generation_task(self, task_pk: int, *, countdown: float = 0) -> str:
        """
        将生成任务发布到Celery生成队列。

        返回Celery消息ID。
        """
        self._validate_task_pk(task_pk)
        celery_app = self._load_celery_app()

        try:
            async_result = celery_app.send_task(
                name=self.GENERATION_TASK_NAME,
                args=[
                    task_pk,
                ],
                queue=(settings.CELERY_TASK_DEFAULT_QUEUE),
                routing_key=(settings.CELERY_TASK_DEFAULT_QUEUE),
                headers={
                    "generate_task_pk": task_pk,
                },
                ignore_result=True,
                retry=True,
                **({"countdown": countdown} if countdown else {}),
            )

        except Exception as exc:
            raise CeleryClientError("生成任务发布到Celery失败") from exc

        if not async_result.id:
            raise CeleryClientError("Celery未返回消息ID")

        return str(async_result.id)


celery_client = CeleryClient()


def validate_celery_runtime() -> None:
    environment = str(settings.APP_ENV or "production").strip().lower()
    if environment in {"production", "staging"}:
        CeleryClient._load_celery_app()
