from django.db import models


class Canvas(models.Model):
    """用户当前可编辑的无限画布文档。"""

    STATUS_DRAFT = "draft"
    STATUS_PUBLISHED = "published"
    STATUS_ARCHIVED = "archived"
    STATUS_DELETED = "deleted"

    STATUS_CHOICES = [
        (STATUS_DRAFT, "草稿"),
        (STATUS_PUBLISHED, "已发布"),
        (STATUS_ARCHIVED, "已归档"),
        (STATUS_DELETED, "已删除"),
    ]

    id = models.BigAutoField(primary_key=True)
    canvas_no = models.CharField(max_length=64, unique=True)

    # Canvas Backend 不直接依赖 Common Backend 的 User/File Django 模型，
    # 数据库中仍由跨 schema 外键保证引用完整性。
    user_id = models.BigIntegerField()
    title = models.CharField(max_length=200)
    description = models.TextField(null=True, blank=True)
    schema_version = models.PositiveIntegerField(default=1)
    nodes = models.JSONField(default=list)
    edges = models.JSONField(default=list)
    viewport = models.JSONField(default=dict)
    metadata = models.JSONField(default=dict)
    cover_url = models.TextField(null=True, blank=True)
    cover_file_id = models.BigIntegerField(null=True, blank=True)
    node_count = models.PositiveIntegerField(default=0)
    edge_count = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
    )
    revision = models.PositiveBigIntegerField(default=1)
    last_opened_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata_canvas"
        db_table = '"hidata_canvas"."canvases"'
        managed = False
        verbose_name = "Canvas画布"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(schema_version__gte=1),
                name="ck_canvases_schema_version",
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1),
                name="ck_canvases_revision",
            ),
            models.CheckConstraint(
                condition=models.Q(node_count__gte=0),
                name="ck_canvases_node_count",
            ),
            models.CheckConstraint(
                condition=models.Q(edge_count__gte=0),
                name="ck_canvases_edge_count",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "draft",
                        "published",
                        "archived",
                        "deleted",
                    ]
                ),
                name="ck_canvases_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user_id", "status", "updated_at"],
                name="idx_canvases_user_status_updated",
            ),
            models.Index(
                fields=["user_id", "last_opened_at"],
                name="idx_canvases_user_last_opened",
            ),
        ]


class CanvasRevision(models.Model):
    """画布不可变版本，用于恢复、发布快照和审计。"""

    SOURCE_AUTOSAVE = "autosave"
    SOURCE_MANUAL = "manual"
    SOURCE_PUBLISH = "publish"
    SOURCE_RESTORE = "restore"
    SOURCE_MIGRATION = "migration"

    SOURCE_CHOICES = [
        (SOURCE_AUTOSAVE, "自动保存"),
        (SOURCE_MANUAL, "手工操作"),
        (SOURCE_PUBLISH, "发布"),
        (SOURCE_RESTORE, "恢复"),
        (SOURCE_MIGRATION, "迁移"),
    ]

    id = models.BigAutoField(primary_key=True)
    canvas = models.ForeignKey(
        Canvas,
        db_column="canvas_id",
        on_delete=models.CASCADE,
        related_name="revisions",
    )
    revision_no = models.PositiveBigIntegerField()
    schema_version = models.PositiveIntegerField(default=1)
    document = models.JSONField()
    document_sha256 = models.CharField(max_length=64, null=True, blank=True)
    source_type = models.CharField(
        max_length=20,
        choices=SOURCE_CHOICES,
        default=SOURCE_AUTOSAVE,
    )
    source_snapshot_id = models.BigIntegerField(null=True, blank=True)
    created_by = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata_canvas"
        db_table = '"hidata_canvas"."canvas_revisions"'
        managed = False
        constraints = [
            models.UniqueConstraint(
                fields=["canvas", "revision_no"],
                name="uq_canvas_revisions_canvas_revision",
            ),
            models.UniqueConstraint(
                fields=["source_snapshot_id"],
                name="uq_canvas_revisions_source_snapshot",
            ),
            models.CheckConstraint(
                condition=models.Q(revision_no__gt=0, schema_version__gt=0),
                name="ck_canvas_revisions_numbers",
            ),
        ]
        indexes = [
            models.Index(
                fields=["canvas", "-created_at"],
                name="idx_canvas_revisions_canvas_created",
            ),
        ]


class CanvasTaskLink(models.Model):
    """画布节点与共享 AI 生成任务的关系。"""

    id = models.BigAutoField(primary_key=True)
    canvas = models.ForeignKey(
        Canvas,
        db_column="canvas_id",
        on_delete=models.CASCADE,
        related_name="task_links",
    )
    node_key = models.CharField(max_length=128, null=True, blank=True)
    generation_task_pk = models.BigIntegerField(db_column="generation_task_pk")
    relation_type = models.CharField(max_length=20, default="generation")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata_canvas"
        db_table = '"hidata_canvas"."canvas_task_links"'
        managed = False
        constraints = [
            models.UniqueConstraint(
                fields=["canvas", "node_key", "generation_task_pk", "relation_type"],
                name="uq_canvas_task_links",
                nulls_distinct=False,
            ),
        ]
        indexes = [
            models.Index(
                fields=["generation_task_pk"],
                name="idx_canvas_task_links_generation_task_pk",
            ),
        ]


class CanvasAssetLink(models.Model):
    """画布或节点与共享用户资产的关系。"""

    id = models.BigAutoField(primary_key=True)
    canvas = models.ForeignKey(
        Canvas,
        db_column="canvas_id",
        on_delete=models.CASCADE,
        related_name="asset_links",
    )
    node_key = models.CharField(max_length=128, null=True, blank=True)
    asset_id = models.BigIntegerField()
    relation_type = models.CharField(max_length=20, default="result")
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata_canvas"
        db_table = '"hidata_canvas"."canvas_asset_links"'
        managed = False
        constraints = [
            models.UniqueConstraint(
                fields=["canvas", "node_key", "asset_id", "relation_type"],
                name="uq_canvas_asset_links",
                nulls_distinct=False,
            ),
        ]
        indexes = [
            models.Index(fields=["asset_id"], name="idx_canvas_asset_links_asset"),
        ]
