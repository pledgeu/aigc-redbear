from django.db import models


class User(models.Model):
    """
    用户基础账号表
    """

    id = models.BigAutoField(primary_key=True)
    account = models.CharField(max_length=100, unique=True)
    password_hash = models.CharField(max_length=255)
    username = models.CharField(max_length=50, null=True, blank=True)
    avatar_url = models.TextField(null=True, blank=True)
    role = models.CharField(max_length=20, default="user")
    status = models.SmallIntegerField(default=1)
    last_login_at = models.DateTimeField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "users"
        verbose_name = "用户"

    def __str__(self):
        return self.account


class UserProfile(models.Model):
    """
    用户资料表
    """

    id = models.BigAutoField(primary_key=True)

    user = models.OneToOneField(
        User, db_column="user_id", related_name="profile", on_delete=models.CASCADE
    )

    phone = models.CharField(max_length=30, null=True, blank=True)
    email = models.CharField(max_length=100, null=True, blank=True)
    company = models.CharField(max_length=100, null=True, blank=True)
    bio = models.TextField(null=True, blank=True)
    metadata = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "user_profiles"
        verbose_name = "用户资料"


class PhoneIdentity(models.Model):
    """Verified authentication identity, separate from editable profile phone."""
    phone = models.CharField(max_length=11, primary_key=True)
    user = models.OneToOneField(User, related_name="phone_identity", on_delete=models.CASCADE)
    credentials_initialized = models.BooleanField(default=False)
    verified_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "phone_identities"


class PersonalInvitation(models.Model):
    """One shareable code per account. Only signup attribution earns rewards."""

    user = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE)
    registration_attribution = models.BooleanField(default=True)
    code = models.CharField(max_length=40, unique=True)
    inviter = models.ForeignKey(
        User, null=True, related_name="invited_accounts", on_delete=models.PROTECT
    )

    class Meta:
        app_label = "hidata"
        db_table = "personal_invitations"
