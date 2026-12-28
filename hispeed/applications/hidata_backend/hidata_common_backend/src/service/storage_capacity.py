"""Optional PostgreSQL storage accounting shared by API and generation workers."""
import os

from django.db import connection

from ..model.files_model import File
from ..utils.exception import BusinessException


def account_capacity(user_id: int) -> tuple[int, int] | None:
    """Return (bytes already reserved, provisioned GiB) from the same snapshot.

    No cache across transactions. Callers admitting writes still lock the user.
    Never interpret a missing installation or disabled triggers as free space.
    """
    enabled = os.environ.get("HISPEED_STORAGE_COUNTERS", "0")
    if enabled == "0":
        return None
    if enabled != "1" or connection.vendor != "postgresql":
        raise BusinessException("存储计量配置不可用", 503)
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT COALESCE((SELECT used_bytes FROM hispeed_capacity.storage_bytes WHERE user_id = %s), 0),
                   COALESCE((SELECT limit_gib FROM hispeed_capacity.allocations
                             WHERE user_id = %s AND expires_at > statement_timestamp()), 0)
            WHERE (SELECT count(*) FROM pg_catalog.pg_trigger
                   WHERE tgrelid = %s::regclass AND tgname IN ('hs_storage_change', 'hs_storage_reset')
                     AND tgenabled IN ('O', 'A')
                     AND tgfoid = 'hispeed_capacity.track_bytes()'::regprocedure) = 2
        """, [user_id, user_id, File._meta.db_table])
        totals = cursor.fetchone()
    if totals is None:
        raise BusinessException("存储计量未就绪，请核对用量", 503)
    return totals[0], totals[1]
