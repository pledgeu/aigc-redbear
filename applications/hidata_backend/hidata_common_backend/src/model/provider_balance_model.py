"""Operations accounts and immutable money movements, independent of user points."""
from django.db import models

try:
    from applications.hidata_backend.hidata_common_backend.src.config.database_layout import DOMAIN_LAYOUT
except ModuleNotFoundError:
    DOMAIN_LAYOUT = False


def balance_table(name):
    return f'"hidata_common"."{name}"' if DOMAIN_LAYOUT else name


class ProviderBalanceAccount(models.Model):
    code = models.CharField(max_length=50, primary_key=True)
    name = models.CharField(max_length=100)
    balance = models.DecimalField(max_digits=20, decimal_places=6, default=0)
    alert_email = models.EmailField(max_length=254, blank=True, default="")
    enabled = models.BooleanField(default=True)  # Email reminders only; accounting always runs.
    tracking_started_at = models.DateTimeField()
    last_synced_at = models.DateTimeField(null=True)
    last_alert_at = models.DateTimeField(null=True)
    last_alert_error = models.CharField(max_length=300, blank=True, default="")
    alert_claimed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = balance_table("provider_balance_accounts")


class ProviderBalanceCall(models.Model):
    task_id = models.CharField(max_length=64, primary_key=True)
    provider_code = models.CharField(max_length=50, db_index=True)
    model_code = models.CharField(max_length=100)
    model_name = models.CharField(max_length=100)
    provider_request_id = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=20)
    billable = models.BooleanField(default=False)
    cost_cny = models.DecimalField(max_digits=20, decimal_places=6, null=True)
    cost_source = models.CharField(max_length=20, default="missing")
    manual_override = models.BooleanField(default=False)
    debited_cny = models.DecimalField(max_digits=20, decimal_places=6, default=0)
    occurred_at = models.DateTimeField(db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = balance_table("provider_balance_calls")


class ProviderBalanceTransaction(models.Model):
    id = models.BigAutoField(primary_key=True)
    provider_code = models.CharField(max_length=50, db_index=True)
    kind = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=20, decimal_places=6)
    balance_before = models.DecimalField(max_digits=20, decimal_places=6)
    balance_after = models.DecimalField(max_digits=20, decimal_places=6)
    task_id = models.CharField(max_length=64, blank=True, default="")
    request_id = models.CharField(max_length=64, null=True, unique=True)
    actor = models.CharField(max_length=100, blank=True, default="")
    note = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = balance_table("provider_balance_transactions")
