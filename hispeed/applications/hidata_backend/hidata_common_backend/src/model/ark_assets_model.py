from django.db import models

from applications.hidata_backend.hidata_common_backend.src.model.files_model import (
    File,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
)


class ArkProviderAccount(models.Model):
    """
    火山方舟账号、环境和配额。

    对应已经存在的hidata_ai.ark_provider_accounts表。
    credential_ref只保存环境变量或密钥管理系统引用，禁止保存明文AK/SK。
    """

    class Environment(models.TextChoices):
        PRODUCTION = "P", "生产"
        STAGING = "S", "测试"
        DEVELOPMENT = "D", "开发"

    class Status(models.IntegerChoices):
        DISABLED = 0, "禁用"
        ACTIVE = 1, "正常"
        DRAINING = 2, "排空中"

    id = models.BigAutoField(primary_key=True)
    account_key = models.CharField(max_length=64, unique=True)
    display_name = models.CharField(max_length=100)
    provider = models.CharField(max_length=32, default="volcengine")
    environment_code = models.CharField(
        max_length=1,
        choices=Environment.choices,
        default=Environment.PRODUCTION,
    )
    region = models.CharField(max_length=64, default="cn-beijing")
    project_name = models.CharField(max_length=128, default="default")
    credential_ref = models.CharField(max_length=128)
    group_quota = models.IntegerField(default=50)
    asset_quota = models.BigIntegerField(null=True, blank=True)
    create_asset_qpm = models.IntegerField(null=True, blank=True)
    remote_group_used = models.IntegerField(default=0)
    remote_asset_used = models.BigIntegerField(default=0)
    last_quota_synced_at = models.DateTimeField(null=True, blank=True)
    status = models.SmallIntegerField(choices=Status.choices, default=Status.ACTIVE)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "ark_provider_accounts"
        managed = False
        verbose_name = "火山方舟账号"


class ArkAssetGroup(models.Model):
    """
    火山方舟人像资产组池。

    虚拟人像使用pooled共享分片，不能按用户一人一组。
    """

    class GroupType(models.TextChoices):
        VIRTUAL_PORTRAIT = "AIGC", "虚拟人像"
        REAL_PORTRAIT = "LivenessFace", "真人人像"

    class AllocationMode(models.TextChoices):
        POOLED = "pooled", "共享分片"
        DEDICATED = "dedicated", "独占组"
        SYSTEM = "system", "平台公共组"

    class Status(models.TextChoices):
        ACTIVE = "active", "可分配"
        DRAINING = "draining", "排空中"
        FULL = "full", "已满"
        DISABLED = "disabled", "禁用"
        DELETED = "deleted", "远端已删除"

    id = models.BigAutoField(primary_key=True)
    provider_account = models.ForeignKey(
        ArkProviderAccount,
        db_column="provider_account_id",
        related_name="asset_groups",
        on_delete=models.RESTRICT,
    )
    group_id = models.CharField(max_length=100)
    group_name = models.CharField(max_length=100)
    group_type = models.CharField(
        max_length=32,
        choices=GroupType.choices,
        default=GroupType.VIRTUAL_PORTRAIT,
    )
    allocation_mode = models.CharField(
        max_length=20,
        choices=AllocationMode.choices,
        default=AllocationMode.POOLED,
    )
    shard_no = models.SmallIntegerField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    asset_count = models.BigIntegerField(default=0)
    soft_asset_limit = models.BigIntegerField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "hidata"
        db_table = "ark_asset_groups"
        managed = False
        verbose_name = "火山方舟人像资产组"


class ArkPortraitAsset(models.Model):
    """
    用户文件与火山方舟人像Asset的映射。

    provider_asset_name是机器恢复名称，不应直接暴露为用户可编辑字段。
    """

    class PortraitKind(models.TextChoices):
        VIRTUAL = "virtual", "虚拟人像"
        REAL = "real", "真人人像"

    class AssetType(models.TextChoices):
        IMAGE = "Image", "图片"
        VIDEO = "Video", "视频"
        AUDIO = "Audio", "音频"

    class Visibility(models.TextChoices):
        PRIVATE = "private", "私有"
        SHARED = "shared", "共享"
        SYSTEM = "system", "平台公共"

    class Status(models.TextChoices):
        PENDING = "PENDING", "待提交"
        UPLOADING = "UPLOADING", "提交中"
        PROCESSING = "PROCESSING", "远端处理中"
        ACTIVE = "ACTIVE", "可用"
        FAILED = "FAILED", "失败"
        DELETING = "DELETING", "删除中"
        DELETED = "DELETED", "已删除"

    id = models.BigAutoField(primary_key=True)
    provider_account = models.ForeignKey(
        ArkProviderAccount,
        db_column="provider_account_id",
        related_name="portrait_assets",
        on_delete=models.RESTRICT,
    )
    environment_code = models.CharField(
        max_length=1,
        choices=ArkProviderAccount.Environment.choices,
    )
    group_record = models.ForeignKey(
        ArkAssetGroup,
        db_column="group_record_id",
        related_name="portrait_assets",
        on_delete=models.RESTRICT,
    )
    owner_user = models.ForeignKey(
        User,
        db_column="owner_user_id",
        related_name="ark_portrait_assets",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
    )
    source_file = models.ForeignKey(
        File,
        db_column="source_file_id",
        related_name="ark_portrait_assets",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
    )
    recovery_key = models.CharField(max_length=26, unique=True)
    idempotency_key = models.CharField(max_length=128)
    asset_id = models.CharField(max_length=100, null=True, blank=True)
    display_name = models.CharField(max_length=100)
    provider_asset_name = models.CharField(max_length=64)
    portrait_kind = models.CharField(
        max_length=20,
        choices=PortraitKind.choices,
        default=PortraitKind.VIRTUAL,
    )
    asset_type = models.CharField(
        max_length=20,
        choices=AssetType.choices,
        default=AssetType.IMAGE,
    )
    visibility = models.CharField(
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.PRIVATE,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    source_checksum = models.CharField(max_length=64, null=True, blank=True)
    provider_request_id = models.CharField(max_length=128, null=True, blank=True)
    attempt_count = models.IntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=100, null=True, blank=True)
    last_error_message = models.TextField(null=True, blank=True)
    provider_created_at = models.DateTimeField(null=True, blank=True)
    provider_updated_at = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "hidata"
        db_table = "ark_portrait_assets"
        managed = False
        verbose_name = "火山方舟人像资产"


class ArkPortraitAssetGrant(models.Model):
    """
    火山方舟人像资产对用户的授权关系。
    """

    class Permission(models.TextChoices):
        USE = "use", "仅使用"
        MANAGE = "manage", "使用并管理授权"

    id = models.BigAutoField(primary_key=True)
    asset_record = models.ForeignKey(
        ArkPortraitAsset,
        db_column="asset_record_id",
        related_name="grants",
        on_delete=models.CASCADE,
    )
    user = models.ForeignKey(
        User,
        db_column="user_id",
        related_name="ark_portrait_asset_grants",
        on_delete=models.CASCADE,
    )
    permission = models.CharField(
        max_length=20,
        choices=Permission.choices,
        default=Permission.USE,
    )
    granted_by_user = models.ForeignKey(
        User,
        db_column="granted_by_user_id",
        related_name="issued_ark_portrait_asset_grants",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "ark_portrait_asset_grants"
        managed = False
        verbose_name = "火山方舟人像资产授权"
