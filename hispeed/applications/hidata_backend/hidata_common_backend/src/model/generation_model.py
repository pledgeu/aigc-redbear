from django.db import models


class GenerateTask(models.Model):
    """
    AIGC生成任务表
    """

    id = models.BigAutoField(primary_key=True)

    task_id = models.CharField(
        max_length=64,
        unique=True,
        db_column="task_id",
    )

    # 客户端提交生成任务时提供的幂等键。
    #
    # 同一个用户使用相同幂等键重复请求时，
    # 返回第一次创建的任务，
    # 不再重复创建任务或冻结积分。
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)

    # 创建请求的SHA-256摘要。
    #
    # 用于识别同一个幂等键是否被用于
    # 不同的请求内容。
    request_hash = models.CharField(max_length=64, null=True, blank=True)

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="generate_tasks",
        on_delete=models.CASCADE,
    )

    model = models.ForeignKey(
        "hidata.AiModel",
        db_column="model_id",
        related_name="generate_tasks",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    task_type = models.CharField(max_length=50)

    status = models.CharField(max_length=20, default="pending")

    progress = models.IntegerField(default=0)

    title = models.CharField(max_length=200, null=True, blank=True)

    prompt = models.TextField(null=True, blank=True)

    negative_prompt = models.TextField(null=True, blank=True)

    params = models.JSONField(default=dict)

    input_files = models.JSONField(default=list)

    result_summary = models.JSONField(default=dict)

    pricing_snapshot = models.JSONField(default=dict)

    quoted_point = models.BigIntegerField(default=0)

    cost_point = models.BigIntegerField(default=0)

    provider_task_id = models.CharField(max_length=255, null=True, blank=True)

    # Celery消息投递状态。
    #
    # pending：尚未确认投递；
    # published：已经成功发布到Broker；
    # failed：最近一次发布失败，等待重试。
    dispatch_status = models.CharField(max_length=20, default="pending")

    # 消息投递尝试次数。
    dispatch_attempts = models.PositiveIntegerField(default=0)

    # 最近一次尝试向Broker投递的时间。
    last_dispatch_at = models.DateTimeField(null=True, blank=True)

    # 最近一次成功投递生成的Celery任务ID。
    #
    # 主要用于日志追踪和管理后台故障排查，
    # 不作为业务幂等判断依据。
    last_celery_task_id = models.CharField(max_length=64, null=True, blank=True)

    # 最近一次消息投递失败原因。
    #
    # 仅用于内部排查，不直接返回前端。
    dispatch_error = models.TextField(null=True, blank=True)

    error_code = models.CharField(max_length=100, null=True, blank=True)

    error_message = models.TextField(null=True, blank=True)

    submitted_at = models.DateTimeField(auto_now_add=True)

    started_at = models.DateTimeField(null=True, blank=True)

    finished_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "generate_tasks"
        verbose_name = "生成任务"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "user",
                    "idempotency_key",
                ],
                name=("uq_generate_task_user_idempotency_key"),
            ),
            models.CheckConstraint(
                condition=models.Q(
                    dispatch_status__in=[
                        "pending",
                        "published",
                        "failed",
                    ]
                ),
                name="ck_gen_task_dispatch_status",
            ),
            models.CheckConstraint(
                condition=models.Q(dispatch_attempts__gte=0),
                name="ck_gen_task_dispatch_attempts",
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "user",
                    "status",
                ],
                name=("idx_gen_task_user_status"),
            ),
            models.Index(
                fields=[
                    "user",
                    "submitted_at",
                ],
                name=("idx_gen_task_user_submit"),
            ),
            models.Index(
                fields=[
                    "status",
                    "dispatch_status",
                    "submitted_at",
                ],
                name="idx_gen_task_dispatch",
            ),
        ]


class GenerateTaskOutput(models.Model):
    """
    AIGC任务输出结果表
    """

    id = models.BigAutoField(primary_key=True)

    task = models.ForeignKey(
        GenerateTask,
        db_column="generation_task_pk",
        related_name="outputs",
        on_delete=models.CASCADE,
    )

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="task_outputs",
        on_delete=models.CASCADE,
    )

    output_type = models.CharField(max_length=50)

    file = models.ForeignKey(
        "hidata.File",
        db_column="file_id",
        null=True,
        blank=True,
        related_name="outputs",
        on_delete=models.SET_NULL,
    )

    content = models.TextField(null=True, blank=True)

    metadata = models.JSONField(default=dict)

    sort_order = models.IntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "generate_task_outputs"
        verbose_name = "任务输出"


class UserAsset(models.Model):
    """
    用户作品资产表
    """

    id = models.BigAutoField(primary_key=True)

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="assets",
        on_delete=models.CASCADE,
    )

    task = models.ForeignKey(
        GenerateTask,
        db_column="generation_task_pk",
        related_name="assets",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    output = models.ForeignKey(
        GenerateTaskOutput,
        db_column="output_id",
        related_name="assets",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    file = models.ForeignKey(
        "hidata.File",
        db_column="file_id",
        related_name="assets",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    asset_type = models.CharField(max_length=50)

    title = models.CharField(max_length=200, null=True, blank=True)

    description = models.TextField(null=True, blank=True)

    visibility = models.CharField(max_length=20, default="private")

    metadata = models.JSONField(default=dict)

    status = models.SmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "user_assets"
        verbose_name = "用户作品"
