"""Reserve a single Canvas upload while keeping network I/O outside DB locks."""
from time import sleep

from django.db import transaction

from ..model.files_model import File
from ..utils.exception import BusinessException
from .storage_quota_service import ensure_storage_available, lock_storage_owner


def _identity(record: File) -> tuple:
    meta = record.metadata
    return (
        record.checksum, record.file_size, record.file_type, record.mime_type,
        meta.get("canvas_id"), meta.get("workflow_id"), meta.get("node_id"),
        meta.get("node_type"), meta.get("generation_mode"),
        meta.get("upload_original_folder", meta.get("library_folder", "")),
    )


def reserve_upload(candidate: File) -> File:
    """Return a new pending reservation to its writer, or an uploaded receipt."""
    recovery_id = candidate.metadata["upload_recovery_id"]
    with transaction.atomic():
        # This same owner row protects every quota reservation. Check for a
        # replay before enforcing quota: even a full account can read a receipt.
        lock_storage_owner(candidate.user_id)
        previous = File.objects.filter(
            user_id=candidate.user_id, metadata__upload_recovery_id=recovery_id,
        ).order_by("-id").first()
        if previous is None:
            ensure_storage_available(candidate.user_id, candidate.file_size)
            if "library_folder" in candidate.metadata:
                candidate.metadata["upload_original_folder"] = candidate.metadata["library_folder"]
            candidate.save()
            return candidate
        if previous.status not in (0, 1) or not candidate.checksum or _identity(previous) != _identity(candidate):
            raise BusinessException("上传记录已变更，请重新选择素材", status_code=409)
        if previous.status == 1:
            return previous

    # Join a short overlapping upload without holding the owner lock.
    # Larger transfers get a retryable response; never return a pending ID.
    for delay in (0.04, 0.1, 0.25, 0.5):
        sleep(delay)
        current = File.objects.filter(user_id=candidate.user_id, id=previous.pk).first()
        if current is None:
            break
        if current.status == 1:
            return current
    raise BusinessException("素材暂未上传完成，请稍后重试", status_code=503)
