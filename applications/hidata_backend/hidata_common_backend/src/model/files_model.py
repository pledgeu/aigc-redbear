from django.db import models


class File(models.Model):
    """
    文件元信息表
    """

    id = models.BigAutoField(primary_key=True)

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="files",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    file_name = models.CharField(max_length=255)

    original_name = models.CharField(max_length=255, null=True, blank=True)

    file_type = models.CharField(max_length=50, null=True, blank=True)

    mime_type = models.CharField(max_length=100, null=True, blank=True)

    file_ext = models.CharField(max_length=20, null=True, blank=True)

    file_size = models.BigIntegerField(null=True, blank=True)

    storage_type = models.CharField(max_length=50, default="local")

    storage_path = models.TextField()

    public_url = models.TextField(null=True, blank=True)

    checksum = models.CharField(max_length=128, null=True, blank=True)

    metadata = models.JSONField(default=dict)

    status = models.SmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "files"
        verbose_name = "文件"
