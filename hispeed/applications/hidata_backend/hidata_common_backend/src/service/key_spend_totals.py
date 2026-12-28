"""Optional transactional PostgreSQL totals. Never treat an unavailable rollup as zero."""
import os

from django.db import DatabaseError, connection

from ..model.open_platform_model import OpenApiKey, OpenGeneration
from ..model.generation_model import GenerateTask
from ..utils.exception import BusinessException


def for_key(key):
    if os.getenv("HISPEED_KEY_TOTALS", "0") == "0":
        return None
    if os.environ["HISPEED_KEY_TOTALS"] != "1" or connection.vendor != "postgresql":
        raise BusinessException("密钥用量统计配置不可用", 503)
    # Only identifiers from static Django metadata. No request data is interpolated.
    family = "k.budget_id" if key.budget_id else "k.id"
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"""
                SELECT sum(b.spent), sum(b.reserved), sum(b.invalid),
                       bool_or(b.key_id IS NULL AND EXISTS (
                           SELECT 1 FROM {OpenGeneration._meta.db_table} g
                           WHERE g.application_id=k.application_id AND g.key_id=k.id AND g.task_id IS NOT NULL
                       )), count(*)
                FROM {OpenApiKey._meta.db_table} k
                LEFT JOIN hispeed_spend.by_key b
                  ON b.application_id=k.application_id AND b.key_id=k.id
                WHERE k.application_id=%s AND {family}=%s
                  AND (SELECT count(*) FROM pg_catalog.pg_trigger
                       WHERE tgenabled IN ('O', 'A') AND (
                         (tgrelid=%s::regclass AND tgname IN ('hs_budget_link','hs_budget_reset')
                          AND tgfoid='hispeed_spend.on_link()'::regprocedure)
                         OR (tgrelid=%s::regclass AND tgname='hs_budget_task'
                          AND tgfoid='hispeed_spend.on_task()'::regprocedure)))=3
            """, [key.application_id, key.budget_id or key.pk,
                  OpenGeneration._meta.db_table, GenerateTask._meta.db_table])
            spent, reserved, invalid, missing, keys = cursor.fetchone()
    except DatabaseError:
        raise BusinessException("密钥用量统计不可用", 503) from None
    if not keys or invalid or missing:
        raise BusinessException("密钥用量统计需核对", 503)
    if spent is None:
        return {}
    return {key.budget_id or key.pk: {"spent": spent, "reserved": reserved}}
