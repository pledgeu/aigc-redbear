import uuid

from django.db import models

from .ai_model import AiModel
from .generation_model import GenerateTask
from .files_model import File
from .users_model import User


class OpenApplication(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_applications"


class OpenApiKeyBudget(models.Model):
    """A credential family retains its spending ceiling across key rotation."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(OpenApplication, on_delete=models.PROTECT, related_name="+")
    spend_limit_cny = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_api_key_budgets"


class OpenApiKey(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(OpenApplication, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=100)
    prefix = models.CharField(max_length=24)
    digest = models.CharField(max_length=64, unique=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True)
    budget = models.ForeignKey(OpenApiKeyBudget, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        app_label = "hidata"
        db_table = "open_api_keys"


class OpenModelPublication(models.Model):
    id = models.BigAutoField(primary_key=True)
    public_id = models.CharField(max_length=100, unique=True)
    model = models.ForeignKey(AiModel, on_delete=models.PROTECT, related_name="+")
    task_type = models.CharField(max_length=32, default="text_to_image")
    open_image_connection_id = models.UUIDField(null=True, blank=True)
    open_media_connection_id = models.UUIDField(null=True, blank=True)
    display_name = models.CharField(max_length=100)
    description = models.TextField(default="")
    defaults = models.JSONField(default=dict)
    parameters = models.JSONField(default=dict)
    input_schema = models.JSONField(default=dict)
    active_version = models.PositiveIntegerField(default=1)
    enabled = models.BooleanField(default=False)
    # Mutable import lifecycle, separate from immutable execution/version data.
    # Manual publication changes clear this marker before the next sync.
    supplier_sync_state = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_model_publications"


class OpenModelPublicationVersion(models.Model):
    publication = models.ForeignKey(OpenModelPublication, on_delete=models.PROTECT, related_name="+")
    model = models.ForeignKey(AiModel, on_delete=models.PROTECT, related_name="+")
    open_image_connection_id = models.UUIDField(null=True, blank=True)
    open_media_connection_id = models.UUIDField(null=True, blank=True)
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Published model versions are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Published model versions are immutable")

    class Meta:
        app_label = "hidata"
        db_table = "open_model_publication_versions"
        constraints = [models.UniqueConstraint(
            fields=["publication", "version"], name="uq_open_publication_version"
        )]


class OpenApplicationFile(models.Model):
    file = models.OneToOneField(File, primary_key=True, on_delete=models.CASCADE, related_name="+")
    application = models.ForeignKey(OpenApplication, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_application_files"


class OpenGeneration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(OpenApplication, on_delete=models.PROTECT, related_name="+")
    key = models.ForeignKey(OpenApiKey, null=True, on_delete=models.PROTECT, related_name="+")
    # Reserve the application/idempotency pair before quoting. The task and its
    # public link become visible together when the enclosing transaction commits.
    task = models.OneToOneField(GenerateTask, null=True, on_delete=models.PROTECT, related_name="+")
    public_model = models.CharField(max_length=100)
    source = models.CharField(max_length=16)
    idempotency_digest = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_generations"
        constraints = [models.UniqueConstraint(
            fields=["application", "idempotency_digest"], name="uq_open_gen_app_idempotency"
        )]
        indexes = [models.Index(fields=["application", "-created_at"], name="ix_open_gen_app_created")]
