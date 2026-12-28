from __future__ import annotations

import uuid

from django.contrib.postgres.fields import ArrayField
from django.db import models


def database_table(name):
    return f'"hidata_common"."{name}"'


class SnapshotDigestField(models.CharField):
    """The managed=False production snapshot table stores a fixed SHA-256 hex digest."""

    def db_type(self, connection):
        if connection.vendor == "postgresql":
            return "character(64)"
        return super().db_type(connection)


class ShowcaseProject(models.Model):
    """A public gallery card for one complete creator project."""

    id = models.BigAutoField(primary_key=True)
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    owner = models.ForeignKey(
        "hidata.User",
        db_column="owner_user_id",
        related_name="showcase_projects",
        on_delete=models.PROTECT,
    )
    project_type = models.CharField(max_length=50)
    source_project_key = models.CharField(max_length=128)
    title = models.CharField(max_length=200)
    description = models.TextField(null=True, blank=True)
    category = models.CharField(max_length=50, null=True, blank=True)
    tags = ArrayField(
        models.CharField(max_length=50),
        default=list,
    )
    current_snapshot = models.ForeignKey(
        "hidata.ShowcaseProjectSnapshot",
        db_column="current_snapshot_id",
        related_name="current_for_projects",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    cover_resource = models.ForeignKey(
        "hidata.ShowcaseSnapshotResource",
        db_column="cover_resource_id",
        related_name="cover_for_projects",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )
    status = models.CharField(max_length=20, default="pending")
    is_featured = models.BooleanField(default=False)
    sort_weight = models.IntegerField(default=0)
    quality_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    reviewed_by = models.ForeignKey(
        "hidata.User",
        db_column="reviewed_by",
        related_name="reviewed_showcase_projects",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    review_note = models.TextField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    offline_at = models.DateTimeField(null=True, blank=True)
    view_count = models.BigIntegerField(default=0)
    like_count = models.BigIntegerField(default=0)
    favorite_count = models.BigIntegerField(default=0)
    remix_count = models.BigIntegerField(default=0)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = database_table("showcase_projects")
        managed = False
        constraints = (
            models.UniqueConstraint(
                fields=["owner", "project_type", "source_project_key"],
                name="uk_showcase_projects_source",
            ),
        )


class ShowcaseProjectSnapshot(models.Model):
    """An immutable server-generated project version captured at publish time."""

    id = models.BigAutoField(primary_key=True)
    showcase_project = models.ForeignKey(
        ShowcaseProject,
        db_column="showcase_project_id",
        related_name="snapshots",
        on_delete=models.CASCADE,
    )
    version_no = models.PositiveIntegerField()
    created_by = models.ForeignKey(
        "hidata.User",
        db_column="created_by",
        related_name="created_showcase_snapshots",
        on_delete=models.PROTECT,
    )
    source_updated_at = models.DateTimeField(null=True, blank=True)
    snapshot_schema_version = models.PositiveIntegerField(default=1)
    snapshot_payload = models.JSONField()
    snapshot_sha256 = SnapshotDigestField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = database_table("showcase_project_snapshots")
        managed = False
        constraints = (
            models.UniqueConstraint(
                fields=["showcase_project", "version_no"],
                name="uk_showcase_snapshots_version",
            ),
        )


class ShowcaseSnapshotResource(models.Model):
    """A platform-owned immutable resource copied for a published snapshot."""

    id = models.BigAutoField(primary_key=True)
    snapshot = models.ForeignKey(
        ShowcaseProjectSnapshot,
        db_column="snapshot_id",
        related_name="resources",
        on_delete=models.CASCADE,
    )
    logical_key = models.CharField(max_length=160)
    resource_role = models.CharField(max_length=50)
    media_type = models.CharField(max_length=50, null=True, blank=True)
    mime_type = models.CharField(max_length=100, null=True, blank=True)
    file_ext = models.CharField(max_length=20, null=True, blank=True)
    file_size = models.BigIntegerField(null=True, blank=True)
    storage_type = models.CharField(max_length=50, default="oss")
    storage_path = models.TextField()
    checksum = models.CharField(max_length=128, null=True, blank=True)
    source_file = models.ForeignKey(
        "hidata.File",
        db_column="source_file_id",
        related_name="showcase_snapshot_copies",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = database_table("showcase_snapshot_resources")
        managed = False
        constraints = (
            models.UniqueConstraint(
                fields=["snapshot", "logical_key"],
                name="uk_showcase_resources_logical_key",
            ),
        )


class ShowcaseProjectRemix(models.Model):
    """An idempotent clone request from a snapshot into another user's project."""

    id = models.BigAutoField(primary_key=True)
    request_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    showcase_project = models.ForeignKey(
        ShowcaseProject,
        db_column="showcase_project_id",
        related_name="remixes",
        on_delete=models.PROTECT,
    )
    snapshot = models.ForeignKey(
        ShowcaseProjectSnapshot,
        db_column="snapshot_id",
        related_name="remixes",
        on_delete=models.PROTECT,
    )
    target_user = models.ForeignKey(
        "hidata.User",
        db_column="target_user_id",
        related_name="showcase_remixes",
        on_delete=models.PROTECT,
    )
    target_project_type = models.CharField(max_length=50)
    target_project_key = models.CharField(
        max_length=128,
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=20, default="pending")
    idempotency_key = models.CharField(max_length=128)
    error_code = models.CharField(max_length=100, null=True, blank=True)
    error_message = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "hidata"
        db_table = database_table("showcase_project_remixes")
        managed = False
        constraints = (
            models.UniqueConstraint(
                fields=["target_user", "idempotency_key"],
                name="uk_showcase_remixes_idempotency",
            ),
        )
