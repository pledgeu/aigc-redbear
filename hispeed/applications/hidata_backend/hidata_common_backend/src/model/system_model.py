from django.db import models


class SystemConfig(models.Model):
    """
    系统配置表
    """

    id = models.BigAutoField(primary_key=True)

    config_key = models.CharField(max_length=100, unique=True)

    config_value = models.JSONField(default=dict)

    description = models.TextField(null=True, blank=True)

    is_public = models.BooleanField(default=False)

    status = models.SmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "system_configs"
        verbose_name = "系统配置"


class OperationLog(models.Model):
    """
    后台操作日志
    """

    id = models.BigAutoField(primary_key=True)

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="operation_logs",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    username = models.CharField(max_length=100, null=True, blank=True)

    action = models.CharField(max_length=100)

    resource_type = models.CharField(max_length=100, null=True, blank=True)

    resource_id = models.CharField(max_length=100, null=True, blank=True)

    description = models.TextField(null=True, blank=True)

    request_method = models.CharField(max_length=20, null=True, blank=True)

    request_path = models.TextField(null=True, blank=True)

    ip_address = models.CharField(max_length=64, null=True, blank=True)

    user_agent = models.TextField(null=True, blank=True)

    status = models.CharField(max_length=20, default="success")

    error_message = models.TextField(null=True, blank=True)

    metadata = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "operation_logs"
        verbose_name = "操作日志"


class AdminPermission(models.Model):
    """
    后台权限点
    """

    id = models.BigAutoField(primary_key=True)

    code = models.CharField(max_length=100, unique=True)

    name = models.CharField(max_length=100)

    description = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "admin_permissions"
        verbose_name = "后台权限"


class SupportTicket(models.Model):
    """User-submitted support request with an auditable status lifecycle."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        "hidata.User", db_column="user_id", related_name="support_tickets", on_delete=models.CASCADE
    )
    subject = models.CharField(max_length=160)
    description = models.TextField()
    status = models.CharField(max_length=20, default="open")
    priority = models.CharField(max_length=20, default="normal")
    reply = models.TextField(null=True, blank=True)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "hidata"
        db_table = "support_tickets"
        indexes = [models.Index(fields=["user", "status"], name="idx_support_ticket_user_status")]
