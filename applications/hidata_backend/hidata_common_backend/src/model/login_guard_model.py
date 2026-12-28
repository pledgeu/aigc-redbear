from django.db import models


class LoginGuard(models.Model):
    """Durable counters shared by every worker; no password or IP is stored."""

    key = models.CharField(primary_key=True, max_length=80)
    failures = models.PositiveIntegerField(default=0)
    cooldown_until = models.DateTimeField(null=True)
    locked = models.BooleanField(default=False)

    class Meta:
        app_label = "hidata"
        db_table = '"hidata_common"."login_guards"'
