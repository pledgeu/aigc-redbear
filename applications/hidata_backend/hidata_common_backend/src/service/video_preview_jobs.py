"""Bounded asynchronous previews of committed OSS uploads.

A pending marker lives with the file, so a full queue or process restart
can be recovered on the next authenticated playback. No request-owned file
handle, URL or ORM instance is retained by a worker.
"""
from concurrent.futures import ThreadPoolExecutor
import logging
from threading import Lock
from time import time

from django.db import connections, transaction

from ..model.files_model import File
from .video_playback_service import MAX_BYTES, playback_record, prepare_video_preview


logger = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-preview")
_lock = Lock()
_pending = set()
_CAPACITY = 8
_LEASE_SECONDS = 300
_MAX_ATTEMPTS = 3


def _due(record):
    job = (record.metadata or {}).get("playback_job")
    return (
        isinstance(job, dict) and type(job.get("attempts")) is int
        and 0 <= job["attempts"] < _MAX_ATTEMPTS
        and isinstance(job.get("until", 0), (int, float)) and job.get("until", 0) <= time()
        and record.status == 1 and record.user_id and record.storage_type == "oss"
        and record.file_type == "video" and 0 < (record.file_size or 0) <= MAX_BYTES
        and playback_record(record) is record
    )


def _claim(owner, file_id):
    with transaction.atomic():
        current = File.objects.select_for_update().filter(pk=file_id, user_id=owner, status=1).first()
        if not current or not _due(current):
            return None
        current.metadata["playback_job"] = {
            "attempts": current.metadata["playback_job"]["attempts"] + 1,
            "until": time() + _LEASE_SECONDS,
        }
        current.save(update_fields=["metadata"])
        return current


def _run(key):
    try:
        record = _claim(*key)
        if record:
            connections.close_all()
            prepare_video_preview(record, None, claim=record.metadata["playback_job"])
    except Exception as exc:
        # A later playback may resume an expired claim. Keep the original available.
        logger.warning("video_preview_failed file_id=%s error_type=%s", key[1], type(exc).__name__)
    finally:
        with _lock:
            _pending.discard(key)
        connections.close_all()


def _enqueue(key):
    with _lock:
        if key in _pending:
            return
        if len(_pending) >= _CAPACITY:
            logger.info("video_preview_deferred file_id=%s", key[1])
            return
        _pending.add(key)
    try:
        _pool.submit(_run, key)
    except Exception as exc:
        with _lock:
            _pending.discard(key)
        logger.warning("video_preview_queue_failed file_id=%s error_type=%s", key[1], type(exc).__name__)


def schedule_preview(record):
    if _due(record):
        key = (record.user_id, record.id)
        transaction.on_commit(lambda: _enqueue(key))


def browser_media(record):
    """Only the authenticated browser path can wake a deferred preview."""
    if record.file_type == "video" and isinstance(getattr(record, "metadata", None), dict):
        schedule_preview(record)
    return playback_record(record)
