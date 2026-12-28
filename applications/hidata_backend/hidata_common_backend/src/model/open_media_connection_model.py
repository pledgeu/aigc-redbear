from uuid import uuid4
from django.db import models


class OpenMediaConnection(models.Model):
    """Immutable execution configuration. Rotation creates a new connection."""
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    label = models.CharField(max_length=120)
    protocol = models.CharField(max_length=32, default="wavespeed_v3")
    task_type = models.CharField(max_length=32)
    base_url = models.CharField(max_length=1024)
    upstream_model = models.CharField(max_length=180)
    lane_id = models.CharField(max_length=160, default="", blank=True)
    prompt_field = models.CharField(max_length=64, default="prompt")
    image_field = models.CharField(max_length=64, default="image")
    parameter_map = models.JSONField(default=dict)
    catalog = models.JSONField(default=dict)
    secret_ref = models.CharField(max_length=128, default="", blank=True)
    encrypted_key = models.TextField(default="", blank=True)
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_media_connections"
