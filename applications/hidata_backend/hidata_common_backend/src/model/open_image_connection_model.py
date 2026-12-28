from uuid import uuid4

from django.db import models


class OpenImageConnection(models.Model):
    """The execution fields of each version are immutable. Disabling stops new work."""
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    label = models.CharField(max_length=120)
    protocol = models.CharField(max_length=32)
    base_url = models.CharField(max_length=1024)
    upstream_model = models.CharField(max_length=180)
    secret_ref = models.CharField(max_length=128, blank=True, default="")
    encrypted_key = models.TextField(blank=True, default="")
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "open_image_connections"
