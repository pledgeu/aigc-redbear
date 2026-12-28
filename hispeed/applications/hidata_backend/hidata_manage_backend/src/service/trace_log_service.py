from __future__ import annotations

import os
import threading
from collections import Counter, deque
from datetime import UTC, datetime
from typing import Any, ClassVar


class TraceLogService:
    _lock = threading.Lock()
    _counter = 0
    _records: ClassVar[deque[dict[str, Any]]] = deque(
        maxlen=max(100, int(os.getenv("TRACE_LOG_BUFFER_SIZE", "2000")))
    )

    @classmethod
    def append(cls, payload: Any) -> dict[str, Any]:
        data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        with cls._lock:
            cls._counter += 1
            record = {
                "id": cls._counter,
                "received_at": datetime.now(UTC).isoformat(timespec="milliseconds"),
                **data,
            }
            cls._records.append(record)
        return record

    @classmethod
    def timeline(cls, request_id: str) -> dict[str, Any]:
        normalized = request_id.strip()
        with cls._lock:
            items = [
                dict(item)
                for item in cls._records
                if item.get("request_id") == normalized
            ]
        if not items and normalized:
            items = cls._mock_timeline(normalized)
        items.sort(
            key=lambda item: str(item.get("timestamp") or item.get("received_at"))
        )
        services = Counter(str(item.get("service") or "unknown") for item in items)
        return {
            "request_id": normalized,
            "items": items,
            "total": len(items),
            "services": [
                {"service": service, "count": count}
                for service, count in services.most_common()
            ],
            "has_errors": any(
                str(item.get("level") or "").upper() in {"ERROR", "CRITICAL"}
                for item in items
            ),
        }

    @staticmethod
    def _mock_timeline(request_id: str) -> list[dict[str, Any]]:
        base = "2026-09-11T03:00:00."
        return [
            {
                "id": -1,
                "timestamp": f"{base}100+00:00",
                "level": "INFO",
                "service": "hidata_common_backend",
                "logger": "hidata.request",
                "message": "request_completed",
                "request_id": request_id,
                "http_method": "POST",
                "path": "/api/generation/tasks",
                "status_code": 200,
                "elapsed_ms": 38.4,
                "mock": True,
            },
            {
                "id": -2,
                "timestamp": f"{base}120+00:00",
                "level": "INFO",
                "service": "hidata_common_backend",
                "logger": "hidata.outbound",
                "message": "outbound_request_completed",
                "request_id": request_id,
                "target_service": "hidata_aiend",
                "target_path": "/hidata_aiend_image/generate",
                "status_code": 200,
                "elapsed_ms": 21.2,
                "attempt": 1,
                "mock": True,
            },
            {
                "id": -3,
                "timestamp": f"{base}141+00:00",
                "level": "INFO",
                "service": "hidata_aiend",
                "logger": "hidata.request",
                "message": "request_completed",
                "request_id": request_id,
                "http_method": "POST",
                "path": "/hidata_aiend_image/generate",
                "status_code": 200,
                "elapsed_ms": 18.7,
                "mock": True,
            },
        ]
