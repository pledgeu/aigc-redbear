import uuid

from django.db import models
from django.utils import timezone

from .open_platform_model import OpenApplication, OpenGeneration


class OpenWebhookConfig(models.Model):
    """Immutable revisions keep the destination and signing key of accepted tasks stable."""
    id = models.BigAutoField(primary_key=True)
    application = models.ForeignKey(OpenApplication, on_delete=models.PROTECT, related_name="+")
    version = models.PositiveIntegerField()
    url = models.CharField(max_length=2048)
    enabled = models.BooleanField()
    encrypted_key = models.TextField()
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = "hidata"
        db_table = "open_webhook_configs"
        constraints = [models.UniqueConstraint(fields=["application", "version"], name="uq_open_webhook_cfg_version")]


class OpenWebhookDelivery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    generation = models.OneToOneField(OpenGeneration, on_delete=models.PROTECT, related_name="+")
    config = models.ForeignKey(OpenWebhookConfig, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=16, default="awaiting")
    event_type = models.CharField(max_length=32, default="")
    payload = models.TextField(default="")
    attempts = models.PositiveIntegerField(default=0)
    cycle_attempts = models.PositiveIntegerField(default=0)
    manual_retries = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    http_status = models.PositiveSmallIntegerField(null=True)
    last_error = models.CharField(max_length=64, default="")
    created_at = models.DateTimeField(default=timezone.now)
    delivered_at = models.DateTimeField(null=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_webhook_deliveries"
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="ix_open_hook_due"),
            models.Index(fields=["status", "lease_until"], name="ix_open_hook_lease"),
        ]
