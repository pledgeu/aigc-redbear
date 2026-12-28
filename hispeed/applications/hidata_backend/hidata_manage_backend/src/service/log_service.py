from __future__ import annotations

import json
from datetime import datetime
from hashlib import sha256
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from django.db.models import Case, Count, F, JSONField, Prefetch, Q, Sum, When

# Import concrete related models before GenerateTask. The lightweight Django
# setup used by the FastAPI admin service does not auto-discover application
# models, so string relations such as "hidata.AiModel" and "hidata.File" must
# already be registered before select_related/prefetch_related compiles SQL.
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import (
    File,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import seedance_receipts
from applications.hidata_backend.hidata_common_backend.src.utils.generation_error import (
    normalize_generation_error,
)


def _load_redis_cache():
    """Return the optional Redis cache client.

    Admin log APIs must stay browsable in a clean local environment even when
    Redis has not been installed or started yet.  Production can still use the
    shared Common Redis utility; local/dev simply falls back to uncached DB
    reads.
    """
    try:
        from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
            RedisUtilError,
            redis_util,
        )
    except ModuleNotFoundError:
        return None, None
    return redis_util, RedisUtilError


class LogService:
    SHANGHAI_TIMEZONE = ZoneInfo("Asia/Shanghai")
    SUCCESS: ClassVar[set[str]] = {
        "success",
        "succeeded",
        "completed",
        "complete",
        "done",
    }
    RUNNING: ClassVar[set[str]] = {"pending", "processing", "running", "queued"}
    FAILED: ClassVar[set[str]] = {"failed", "cancelled", "canceled", "error"}
    SUMMARY_CACHE_TTL_SECONDS = 15
    USERS_CACHE_TTL_SECONDS = 60
    USERS_CACHE_KEY = "admin:logs:users:v2"

    @staticmethod
    def _channel_fields(task: GenerateTask) -> dict[str, str]:
        if not task.model or task.model.code != seedance_receipts.CODE:
            return {}
        # The list loads private evidence only for the shared model. Never
        # include an upstream receipt or signed media URL in the list.
        summary = task.__dict__.get("_seedance_summary", task.__dict__.get("result_summary"))
        code = seedance_receipts.channel(summary, getattr(task, "provider_task_id", None))
        return {"display_model": seedance_receipts.MODEL_ID,
                "provider": seedance_receipts.CHANNELS.get(code, "渠道未确认")}

    @staticmethod
    def _status(value: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in LogService.SUCCESS:
            return "success"
        if normalized in LogService.RUNNING:
            return "running"
        return "failed"

    @staticmethod
    def _preview(task: GenerateTask) -> tuple[str, str, str]:
        media_type = "video" if "video" in task.task_type else "image"
        for output in task.outputs.all():
            file_record = output.file
            if file_record and file_record.status == 1:
                media_url = f"/api/admin/logs/media/{file_record.id}"
                return (
                    media_url,
                    f"{media_url}?thumbnail=true",
                    output.output_type or media_type,
                )
        return "", "", media_type

    @staticmethod
    def _format_shanghai_time(value: datetime | None) -> str:
        if value is None:
            return ""

        return value.astimezone(LogService.SHANGHAI_TIMEZONE).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

    @staticmethod
    def _duration_seconds(
        started_at: datetime | None,
        finished_at: datetime | None,
    ) -> float | None:
        if started_at is None or finished_at is None:
            return None
        return max(
            0.0,
            round(
                (finished_at - started_at).total_seconds(),
                2,
            ),
        )

    @staticmethod
    def _summary_from_groups(status_groups: list[dict[str, Any]]) -> dict[str, int]:
        success_count = sum(
            int(item["task_count"] or 0)
            for item in status_groups
            if str(item["status"] or "").lower() in LogService.SUCCESS
        )
        running_count = sum(
            int(item["task_count"] or 0)
            for item in status_groups
            if str(item["status"] or "").lower() in LogService.RUNNING
        )
        total_count = sum(int(item["task_count"] or 0) for item in status_groups)
        return {
            "success": success_count,
            "running": running_count,
            "failed": total_count - success_count - running_count,
            "cost_point": sum(int(item["cost_point"] or 0) for item in status_groups),
        }

    @staticmethod
    def _serialize(task: GenerateTask) -> dict[str, Any]:
        (
            preview_url,
            preview_thumbnail_url,
            preview_type,
        ) = LogService._preview(task)
        status = LogService._status(task.status)
        quoted_point = int(task.quoted_point or 0)
        cost_point = int(task.cost_point or 0)
        refunded_point = max(quoted_point - cost_point, 0) if status == "failed" else 0
        # Target tasks store execution evidence in result_summary, not source-only columns.
        snapshot = getattr(task, "provider_result_snapshot", None)
        if not isinstance(snapshot, dict):
            snapshot = (
                task.result_summary
                if isinstance(getattr(task, "result_summary", None), dict)
                else {}
            )
        provider_failure = snapshot.get("provider_error")
        provider_succeeded_at = getattr(task, "provider_succeeded_at", None)
        execution_stage = getattr(task, "execution_stage", None)
        if execution_stage is None:
            job = snapshot.get("_provider_job") or {}
            execution_stage = job.get("phase") if isinstance(job, dict) else None
        attempt_count = getattr(task, "attempt_count", None)

        if not isinstance(provider_failure, dict):
            provider_failure = {}
        raw_provider_error = provider_failure.get("message")
        if isinstance(raw_provider_error, (dict, list)):
            raw_provider_error = json.dumps(
                raw_provider_error,
                ensure_ascii=False,
                default=str,
                indent=2,
            )
        raw_provider_error = str(raw_provider_error or "")[:8000]
        failure = normalize_generation_error(
            task.error_code,
            task.error_message,
            raw_provider_error,
        )
        return {
            "id": task.id,
            "task_id": task.task_id,
            **LogService._channel_fields(task),
            "user_id": task.user_id,
            "account": task.user.account,
            "username": task.user.username,
            "task_type": task.task_type,
            "prompt": task.prompt or "",
            "model": task.model.code if task.model else "未记录",
            "quoted_point": quoted_point,
            "cost_point": cost_point,
            "refunded_point": refunded_point,
            "billing_status": (
                "refunded"
                if refunded_point > 0
                else "not_charged"
                if status == "failed" and cost_point == 0
                else "charged"
            ),
            "submitted_time": LogService._format_shanghai_time(task.submitted_at),
            "started_time": LogService._format_shanghai_time(task.started_at),
            "provider_succeeded_time": (
                LogService._format_shanghai_time(provider_succeeded_at)
            ),
            "finished_time": LogService._format_shanghai_time(task.finished_at),
            "queue_duration_seconds": LogService._duration_seconds(
                task.submitted_at,
                task.started_at,
            ),
            "provider_duration_seconds": LogService._duration_seconds(
                task.started_at,
                provider_succeeded_at,
            ),
            "persistence_duration_seconds": LogService._duration_seconds(
                provider_succeeded_at,
                task.finished_at,
            ),
            "total_duration_seconds": LogService._duration_seconds(
                task.submitted_at,
                task.finished_at,
            ),
            "execution_stage": execution_stage,
            "attempt_count": attempt_count,
            "timezone": "Asia/Shanghai",
            "utc_offset": "UTC+8",
            "raw_status": task.status,
            "status": status,
            "root_error": (failure.message or "任务未成功完成，但没有记录错误根因。")
            if status == "failed"
            else "",
            "error_code": failure.code if status == "failed" else "",
            "provider_error_code": (
                str(
                    provider_failure.get("provider_error_code")
                    or failure.provider_error_code
                )
                if status == "failed"
                else ""
            ),
            "provider_http_status": (
                provider_failure.get("http_status") if status == "failed" else None
            ),
            "provider_task_id": str(provider_failure.get("provider_task_id")
                                    or getattr(task, "provider_task_id", None)
                                    or snapshot.get("provider_task_id") or ""),
            "aiend_error_code": (
                str(provider_failure.get("aiend_error_code") or "")
                if status == "failed"
                else ""
            ),
            "failure_category": (failure.category if status == "failed" else ""),
            "failure_guidance": (failure.guidance if status == "failed" else ""),
            "raw_error": (
                raw_provider_error or (task.error_message or "")
                if status == "failed"
                else ""
            ),
            "preview_url": preview_url,
            "preview_thumbnail_url": (preview_thumbnail_url),
            "preview_type": preview_type,
        }

    @staticmethod
    def _serialize_list_item(task: GenerateTask) -> dict[str, Any]:
        """Serialize only fields rendered by a log card."""
        (
            _preview_url,
            preview_thumbnail_url,
            preview_type,
        ) = LogService._preview(task)
        return {
            "id": task.id,
            "task_id": getattr(task, "task_id", ""),
            **LogService._channel_fields(task),
            "user_id": task.user_id,
            "account": task.user.account,
            "username": task.user.username,
            "task_type": task.task_type,
            "model": task.model.code if task.model else "未记录",
            "cost_point": int(task.cost_point or 0),
            "submitted_time": LogService._format_shanghai_time(task.submitted_at),
            "status": LogService._status(task.status),
            "preview_thumbnail_url": preview_thumbnail_url,
            "preview_type": preview_type,
        }

    @staticmethod
    def _base_query(
        keyword: str,
        user_id: int | None,
        media_type: str = "",
    ):
        query = GenerateTask.objects.all()
        if user_id is not None:
            query = query.filter(user_id=user_id)
        media = str(media_type or "").strip().lower()
        if media:
            query = query.filter(task_type__icontains=media)
        value = keyword.strip()
        if value:
            condition = (
                Q(user__username__icontains=value)
                | Q(user__account__icontains=value)
                | Q(task_id__icontains=value)
                | Q(model__code__icontains=value)
                | Q(task_type__icontains=value)
                | Q(prompt__icontains=value)
            )
            if value.lower() in seedance_receipts.MODEL_ID:
                condition |= Q(model__code=seedance_receipts.CODE)
            if value.isdigit():
                condition |= Q(id=int(value))
            query = query.filter(condition)
        return query

    @staticmethod
    def _cached_json(key: str) -> Any | None:
        cache_client, cache_error = _load_redis_cache()
        if cache_client is None or cache_error is None:
            return None
        try:
            return cache_client.get_json(key)
        except cache_error:
            return None

    @staticmethod
    def _cache_json(key: str, value: Any, ttl_seconds: int) -> None:
        cache_client, cache_error = _load_redis_cache()
        if cache_client is None or cache_error is None:
            return
        try:
            cache_client.set_json(key, value, ttl_seconds=ttl_seconds)
        except cache_error:
            return

    @staticmethod
    def list_task_logs(
        status: str,
        keyword: str,
        user_id: int | None,
        limit: int,
        offset: int,
        media_type: str = "",
    ):
        query = LogService._base_query(keyword, user_id, media_type)
        if status == "success":
            query = query.filter(status__in=LogService.SUCCESS)
        elif status == "running":
            query = query.filter(status__in=LogService.RUNNING)
        elif status == "failed":
            query = query.filter(status__in=LogService.FAILED)
        total = query.count()
        rows = (
            query.select_related("user", "model")
            .annotate(_seedance_summary=Case(
                When(model__code=seedance_receipts.CODE, then=F("result_summary")),
                output_field=JSONField(),
            ))
            .only(
                "id",
                "task_id",
                "provider_task_id",
                "user_id",
                "user__account",
                "user__username",
                "model_id",
                "model__code",
                "task_type",
                "cost_point",
                "submitted_at",
                "status",
            )
            .prefetch_related(
                Prefetch(
                    "outputs",
                    queryset=(
                        GenerateTaskOutput.objects.select_related("file").only(
                            "id",
                            "task_id",
                            "output_type",
                            "file_id",
                            "file__id",
                            "file__status",
                        )
                    ),
                )
            )
            .order_by("-submitted_at", "-id")[offset : offset + limit]
        )
        return {
            "items": [LogService._serialize_list_item(task) for task in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @staticmethod
    def get_task_log(task_id: str) -> dict[str, Any] | None:
        query = Q(task_id=task_id)
        if str(task_id).isdigit():
            query |= Q(id=int(task_id))
        task = (
            GenerateTask.objects.select_related("user", "model")
            .prefetch_related("outputs__file")
            .filter(query)
            .first()
        )
        return LogService._serialize(task) if task else None

    @staticmethod
    def task_summary(
        keyword: str,
        user_id: int | None,
    ) -> dict[str, int]:
        cache_source = f"{user_id or 0}:{keyword.strip().lower()}"
        cache_digest = sha256(cache_source.encode("utf-8")).hexdigest()
        cache_key = f"admin:logs:summary:v2:{cache_digest}"
        cached = LogService._cached_json(cache_key)
        if isinstance(cached, dict):
            return {
                "success": int(cached.get("success", 0)),
                "running": int(cached.get("running", 0)),
                "failed": int(cached.get("failed", 0)),
                "cost_point": int(cached.get("cost_point", 0)),
            }

        query = LogService._base_query(keyword, user_id)
        status_groups = list(
            query.values("status").annotate(
                task_count=Count("id"),
                cost_point=Sum("cost_point"),
            )
        )
        summary = LogService._summary_from_groups(status_groups)
        LogService._cache_json(
            cache_key,
            summary,
            LogService.SUMMARY_CACHE_TTL_SECONDS,
        )
        return summary

    @staticmethod
    def list_users() -> list[dict[str, Any]]:
        cached = LogService._cached_json(LogService.USERS_CACHE_KEY)
        if isinstance(cached, list):
            return cached

        task_counts = list(
            GenerateTask.objects.values("user_id")
            .annotate(task_count=Count("id"))
            .order_by("-task_count", "-user_id")
        )
        users_by_id = {
            item["id"]: item
            for item in User.objects.filter(
                id__in=[item["user_id"] for item in task_counts]
            ).values("id", "account", "username")
        }
        users = [
            {
                **users_by_id[item["user_id"]],
                "task_count": item["task_count"],
            }
            for item in task_counts
            if item["user_id"] in users_by_id
        ]
        result = [
            {
                "user_id": item["id"],
                "account": item["account"],
                "username": item["username"] or "",
                "task_count": item["task_count"],
            }
            for item in users
        ]
        LogService._cache_json(
            LogService.USERS_CACHE_KEY,
            result,
            LogService.USERS_CACHE_TTL_SECONDS,
        )
        return result
