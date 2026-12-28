"""Eligibility checks shared by soft deletion, direct uploads and storage maintenance."""
from datetime import datetime, timedelta
import re

from django.db import connection
from django.db.models import Q
from django.utils import timezone

from ..config.settings import settings
from ..model.files_model import File
from ..model.generation_model import GenerateTask
from ..utils.exception import BusinessException
from ..utils.oss_util import OssUtil


MAX_DELETE_ATTEMPTS = 5


def owned_key(record, key):
    return bool(record.user_id and isinstance(key, str)
                and key.startswith(f"hidata_ai/users/{record.user_id}/")
                and OssUtil.OBJECT_KEY_PATTERN.fullmatch(key))


def lock_input_records(task):
    """Serialize acceptance with trashing after validation or an earlier quote."""
    keys = {item["id"]: item["private_open_object_key"] for item in task.input_files or []
            if item.get("private_open_object_key")}
    if not keys:
        return
    rows = File.objects.select_for_update().filter(
        user_id=task.user_id, pk__in=keys, status=1,
    ).order_by("pk").values_list("pk", "storage_path")
    if dict(rows) != keys:
        raise BusinessException(message="输入素材已删除或不可用，请重新选择", status_code=422)


def used_as_input(record, *, active_only=False):
    tasks = GenerateTask.objects.all()
    if active_only:
        tasks = tasks.filter(status__in=("pending", "processing"))
    matches = [{"private_open_object_key": record.storage_path}]
    for key in ("id", "file_id"):
        matches.extend([{key: record.pk}, {key: str(record.pk)}])
    if connection.features.supports_json_field_contains:
        predicate = Q()
        for item in matches:
            predicate |= Q(input_files__contains=[item])
        return tasks.filter(predicate).exists()
    # SQLite has no JSON containment operator. Skip deletion on malformed
    # snapshots or a scan beyond the local safety budget.
    for index, items in enumerate(tasks.values_list("input_files", flat=True).iterator(chunk_size=64)):
        if index >= 2048 or not isinstance(items, list):
            return True
        for item in items:
            if not isinstance(item, dict) or any(match.items() <= item.items() for match in matches):
                return True
    return False


def _has_file_link(file_id):
    """Check physical FKs, including app, asset, gallery and project schemas."""
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute("""
                SELECT ns.nspname, t.relname, a.attname
                FROM pg_constraint AS c
                JOIN pg_class AS t ON t.oid = c.conrelid
                JOIN pg_namespace AS ns ON ns.oid = t.relnamespace
                JOIN pg_attribute AS a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                WHERE c.contype = 'f' AND c.confrelid = to_regclass(%s)
            """, [File._meta.db_table])
            refs = cursor.fetchall()
        elif connection.vendor == "sqlite":
            refs = []
            for table in connection.introspection.table_names(cursor):
                if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", table):
                    return True
                cursor.execute(f'PRAGMA foreign_key_list("{table}")')
                refs.extend((None, table, row[3]) for row in cursor.fetchall() if row[2] == File._meta.db_table)
        else:
            return True
        if not refs:
            return True
        for schema, table, column in refs:
            parts = [table] if schema is None else [schema, table]
            if any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", part) for part in (*parts, column)):
                return True
            ident = ".".join(connection.ops.quote_name(part) for part in parts)
            field = connection.ops.quote_name(column)
            cursor.execute(f"SELECT 1 FROM {ident} WHERE {field} = %s LIMIT 1", [file_id])
            if cursor.fetchone():
                return True
    return False


def can_remove(record, *, preview_key=None):
    """Caller owns the status=2 row lock. Never infer ownership from a URL."""
    if record.status != 2 or not owned_key(record, record.storage_path):
        return False
    keys = [record.storage_path]
    if preview_key:
        if preview_key == record.storage_path or not owned_key(record, preview_key):
            return False
        keys.append(preview_key)
    aliases = File.objects.exclude(pk=record.pk).filter(
        Q(storage_path__in=keys) | Q(metadata__browser_playback__key__in=keys)
    )
    return not (aliases.exists() or _has_file_link(record.pk) or used_as_input(record))


def due_for_purge(record, now):
    metadata = record.metadata or {}
    lifecycle = metadata.get("lifecycle") or {}
    if not isinstance(lifecycle, dict) or (metadata.get("direct_upload") or {}).get("cleanup"):
        return False
    state = lifecycle.get("purge_status")
    count = lifecycle.get("purge_attempts", 0)
    if state not in ("scheduled", "failed", "purging") or type(count) is not int or not 0 <= count < MAX_DELETE_ATTEMPTS:
        return False
    try:
        deleted = datetime.fromisoformat(lifecycle["deleted_at"])
        after = datetime.fromisoformat(lifecycle["purge_after"])
        if timezone.is_naive(deleted) or timezone.is_naive(after) or after < deleted:
            return False
        # The longest existing supplier input URL lasts four days. A shorter
        # configured trash policy must not remove an object still usable by it.
        keep = timedelta(days=max(4, settings.FILE_DELETE_GRACE_DAYS))
        if max(after, deleted + keep) > now:
            return False
        if state == "purging":
            claim = datetime.fromisoformat(lifecycle["purge_claimed_at"])
            if timezone.is_naive(claim) or now - claim < timedelta(minutes=30):
                return False
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return True
