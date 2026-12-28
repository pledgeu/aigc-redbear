from django.db import models


class AiProvider(models.Model):
    """
    AI模型服务商表
    """

    id = models.BigAutoField(primary_key=True)

    code = models.CharField(max_length=50, unique=True)

    name = models.CharField(max_length=100)

    provider_type = models.CharField(max_length=50, null=True, blank=True)

    config = models.JSONField(default=dict)

    status = models.SmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "ai_providers"
        verbose_name = "AI服务商"


class AiModel(models.Model):
    """
    AI模型配置表
    """

    id = models.BigAutoField(primary_key=True)

    provider = models.ForeignKey(
        AiProvider,
        db_column="provider_id",
        related_name="models",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    code = models.CharField(max_length=100, unique=True)

    name = models.CharField(max_length=100)

    model_type = models.CharField(max_length=50)

    input_types = models.JSONField(default=list)

    output_types = models.JSONField(default=list)

    default_params = models.JSONField(default=dict)

    pricing_config = models.JSONField(default=dict)

    status = models.SmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "ai_models"
        verbose_name = "AI模型"
