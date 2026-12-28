"""Dry-run first. Storage I/O follows a committed claim that blocks restoration."""
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from ..model.files_model import File
from .open_local_storage import remove_file
from .storage_lifecycle import MAX_DELETE_ATTEMPTS, can_remove, due_for_purge


class FilePurgeService:
    @staticmethod
    @transaction.atomic
    def _claim(file_id, now, *, dry_run=False):
        record = File.objects.select_for_update(skip_locked=True).filter(pk=file_id, status=2).first()
        if record is None or not due_for_purge(record, now):
            return None
        local = record.storage_type == "local" and record.metadata.get("hispeed_local") is True
        if (record.storage_type != "oss" and not local) or not can_remove(record):
            return None
        if not dry_run:
            lifecycle = record.metadata["lifecycle"]
            lifecycle.update(purge_status="purging", purge_claim=uuid4().hex,
                             purge_claimed_at=now.isoformat(), purge_attempts=lifecycle.get("purge_attempts", 0) + 1)
            record.save(update_fields=["metadata"])
        return record

    @staticmethod
    @transaction.atomic
    def _finish(claim, error_type=None):
        row = File.objects.select_for_update().filter(
            pk=claim.pk, status=2, user_id=claim.user_id, storage_path=claim.storage_path,
            metadata__lifecycle__purge_claim=claim.metadata["lifecycle"]["purge_claim"],
        ).first()
        if row is None:
            return False
        metadata = row.metadata["lifecycle"]
        metadata.pop("purge_claim", None)
        if error_type:
            state = "manual" if metadata["purge_attempts"] >= MAX_DELETE_ATTEMPTS else "failed"
            metadata.update(purge_status=state, purge_error=error_type, purge_failed_at=timezone.now().isoformat())
        else:
            metadata.pop("purge_error", None)
            metadata.update(purge_status="purged", purged_at=timezone.now().isoformat())
            row.status, row.public_url = 3, None
        row.save(update_fields=["metadata", "status", "public_url"])
        return True

    @staticmethod
    def purge_due_files(*, batch_size=100, dry_run=True, after_id=0):
        if transaction.get_connection().in_atomic_block:
            raise RuntimeError("Purge requires a committed claim before storage I/O")
        if type(batch_size) is not int or not 1 <= batch_size <= 1000:
            raise ValueError("Invalid file maintenance batch")
        ids = list(File.objects.filter(
            status=2, pk__gt=after_id, metadata__lifecycle__purge_after__isnull=False,
            metadata__lifecycle__purge_status__in=["scheduled", "failed", "purging"],
        ).order_by("id").values_list("pk", flat=True)[:batch_size])
        report = {"examined": len(ids), "due": 0, "purged": 0, "failed": 0}
        for file_id in ids:
            claim = FilePurgeService._claim(file_id, timezone.now(), dry_run=dry_run)
            if claim is None:
                continue
            report["due"] += 1
            if dry_run:
                continue
            error_type = None
            try:
                remove_file(claim)
            except Exception as exc:
                error_type = type(exc).__name__
            saved = FilePurgeService._finish(claim, error_type)
            report["purged" if saved and not error_type else "failed"] += 1
        return {**report, "next_after_id": ids[-1] if ids else None}
