import uuid

from django.db import models

from applications.hidata_backend.hidata_common_backend.src.model.users_model import User


class AuthSession(models.Model):
    """Server-side, revocable browser/device session."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    user = models.ForeignKey(
        User,
        db_column="user_id",
        related_name="auth_sessions",
        on_delete=models.CASCADE,
    )
    refresh_token_hash = models.CharField(max_length=64)
    previous_refresh_token_hash = models.CharField(
        max_length=64,
        null=True,
        blank=True,
    )
    version = models.PositiveIntegerField(default=1)
    user_agent = models.CharField(
        max_length=255,
        default="",
        blank=True,
    )
    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
    )
    expires_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    rotated_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    mfa_verified_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    revoked_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    revoke_reason = models.CharField(
        max_length=64,
        default="",
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = '"hidata_common"."auth_sessions"'
        indexes = [
            models.Index(
                fields=["user", "revoked_at"],
                name="idx_auth_session_user_active",
            ),
            models.Index(
                fields=["expires_at"],
                name="idx_auth_session_expires",
            ),
        ]
        verbose_name = "认证会话"
