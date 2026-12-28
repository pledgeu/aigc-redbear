from __future__ import annotations

import logging
import os
from collections import Counter, deque
from datetime import UTC, datetime
from typing import Any, ClassVar

from applications.hidata_backend.hidata_manage_backend.src.schema import ClientLogSchema

logger = logging.getLogger("hidata.manage.client_log")


class ClientLogService:
    _records: ClassVar[deque[dict[str, Any]]] = deque(
        maxlen=int(os.getenv("CLIENT_LOG_BUFFER_SIZE", "500") or "500")
    )
    _counter: ClassVar[int] = 0
    LEVELS: ClassVar[set[str]] = {"debug", "info", "warn", "warning", "error"}

    @classmethod
    def append(cls, payload: ClientLogSchema) -> dict[str, Any]:
        cls._counter += 1
        record = cls._normalize(payload, cls._counter)
        cls._records.appendleft(record)
        logger.info(
            "client_log_received",
            extra={
                "client_log_id": record["id"],
                "client_service": record["service"],
                "client_level": record["level"],
                "client_event": record["event"],
                "client_request_id": record["request_id"],
                "client_page_path": record["page_path"],
            },
        )
        return record

    @classmethod
    def list_logs(
        cls,
        *,
        service: str = "",
        level: str = "",
        keyword: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        records = cls._records or deque(cls._seed_records())
        filtered = [
            record
            for record in records
            if cls._matches(record, service=service, level=level, keyword=keyword)
        ]
        page = filtered[offset : offset + limit]
        return {
            "items": page,
            "total": len(filtered),
            "limit": limit,
            "offset": offset,
            "summary": cls.summary(filtered),
        }

    @classmethod
    def summary(cls, records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        source = records if records is not None else list(cls._records)
        if not source:
            source = cls._seed_records()
        level_counts = Counter(str(item.get("level") or "info") for item in source)
        service_counts = Counter(str(item.get("service") or "") for item in source)
        return {
            "total": len(source),
            "errors": level_counts.get("error", 0),
            "warnings": level_counts.get("warn", 0) + level_counts.get("warning", 0),
            "services": [
                {"service": service, "count": count}
                for service, count in service_counts.most_common()
                if service
            ],
            "levels": dict(level_counts),
        }

    @classmethod
    def _normalize(cls, payload: ClientLogSchema, record_id: int) -> dict[str, Any]:
        data = payload.model_dump(mode="json")
        extra = payload.model_extra or {}
        level = str(data.get("level") or "info").lower()
        if level not in cls.LEVELS:
            level = "info"
        if level == "warning":
            level = "warn"
        return {
            "id": record_id,
            "received_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "timestamp": data.get("timestamp") or "",
            "level": level,
            "service": str(data.get("service") or "hidata_frontend")[:80],
            "environment": str(data.get("environment") or "development")[:40],
            "event": str(data.get("event") or "frontend_event")[:120],
            "request_id": str(data.get("request_id") or "")[:128],
            "page_path": str(data.get("page_path") or "")[:512],
            "message": str(data.get("message") or "")[:1000],
            "fields": cls._compact_extra(extra),
        }

    @classmethod
    def _compact_extra(cls, payload: dict[str, Any]) -> dict[str, Any]:
        compact: dict[str, Any] = {}
        for key, value in payload.items():
            if key in {"stack"}:
                compact[key] = str(value)[:2000]
            elif isinstance(value, (str, int, float, bool)) or value is None:
                compact[key] = value if not isinstance(value, str) else value[:1000]
            else:
                compact[key] = str(value)[:1000]
        return compact

    @classmethod
    def _matches(
        cls,
        record: dict[str, Any],
        *,
        service: str,
        level: str,
        keyword: str,
    ) -> bool:
        if service and record.get("service") != service:
            return False
        if level and record.get("level") != level:
            return False
        if keyword:
            haystack = " ".join(
                str(record.get(key) or "")
                for key in ("event", "request_id", "page_path", "message", "service")
            ).lower()
            return keyword.lower() in haystack
        return True

    @classmethod
    def _seed_records(cls) -> list[dict[str, Any]]:
        return [
            {
                "id": 1,
                "received_at": "2026-09-10T08:00:00+00:00",
                "timestamp": "2026-09-10T08:00:00.000Z",
                "level": "info",
                "service": "hidata_manage_frontend",
                "environment": "development",
                "event": "route_transition",
                "request_id": "web_mock_route",
                "page_path": "/admin/system/logs",
                "message": "",
                "fields": {"from_path": "/", "to_path": "/system/logs"},
            },
            {
                "id": 2,
                "received_at": "2026-09-10T08:00:01+00:00",
                "timestamp": "2026-09-10T08:00:01.000Z",
                "level": "warn",
                "service": "hidata_manage_frontend",
                "environment": "development",
                "event": "frontend_request_rejected",
                "request_id": "web_mock_401",
                "page_path": "/admin/system/logs",
                "message": "",
                "fields": {"url": "/api/admin/logs/tasks", "status_code": 401},
            },
        ]
