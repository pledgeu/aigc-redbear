from __future__ import annotations

import json
import logging
import os
import queue
import threading
import urllib.request
from datetime import UTC, datetime
from typing import Any

_ALLOWED_FIELDS = {
    "http_method",
    "path",
    "headers_ms",
    "status_code",
    "elapsed_ms",
    "target_service",
    "target_path",
    "attempt",
    "error_type",
}
_QUEUE: queue.Queue[dict[str, Any]] = queue.Queue(
    maxsize=max(100, int(os.getenv("TRACE_EXPORT_QUEUE_SIZE", "1000")))
)
_STARTED = False
_LOCK = threading.Lock()


class TraceExportHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.name not in {"hidata.request", "hidata.outbound"}:
            return
        payload = {
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": getattr(record, "service", None)
            or os.getenv("SERVICE_NAME", "backend"),
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        payload.update(
            {
                field: getattr(record, field)
                for field in _ALLOWED_FIELDS
                if hasattr(record, field)
            }
        )
        try:
            _QUEUE.put_nowait(payload)
        except queue.Full:
            return


def _export_url() -> str:
    configured = os.getenv("TRACE_EXPORT_URL", "").strip()
    if configured:
        return configured
    if os.getenv("APP_ENV", "development").strip().lower() != "production":
        return "http://127.0.0.1:8005/api/admin/logs/backend"
    return ""


def _worker(url: str) -> None:
    while True:
        payload = _QUEUE.get()
        try:
            request = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=0.5):
                pass
        except Exception:
            pass
        finally:
            _QUEUE.task_done()


def create_trace_export_handler(service_name: str) -> logging.Handler | None:
    global _STARTED
    if service_name == "hispeed_backend" and not os.getenv("TRACE_EXPORT_URL", "").strip():
        # The isolated package has no implicit collector on the host.
        return None
    if service_name == "hidata_manage_backend":
        return None
    url = _export_url()
    if not url:
        return None
    with _LOCK:
        if not _STARTED:
            threading.Thread(target=_worker, args=(url,), daemon=True).start()
            _STARTED = True
    return TraceExportHandler()
