"""Bounded, read-only prediction synchronization for the compatibility API."""
import re
from calendar import monthrange
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from django.core import signing
from django.db.models import Q
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..config.django_config import django_db_connection
from . import open_compat_service as compat
from . import open_generation_reads as reads
from . import open_task_contract as tasks
from .billing_read_snapshot import consistent_billing_read
from .seedance_public import aliases

CURSOR_SALT = "hispeed.compat.predictions.v1"
STATUSES = {value: key for key, value in compat.STATUS.items()}


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    page_size: int = Field(ge=1, le=100)
    uuid: str | None = Field(None, pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    model: str | None = Field(None, pattern=r"^(hispeed/)?[a-z0-9][a-z0-9._-]{0,99}$")
    status: Literal["created", "processing", "completed", "failed", "cancelled", "timeout", "deleted"] | None = None
    created_after: str | None = Field(None, max_length=40)
    created_before: str | None = Field(None, max_length=40)

    @field_validator("created_after", "created_before")
    @classmethod
    def timestamp(cls, value):
        if value is None:
            return None
        try:
            if not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
                r"(?:[.][0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value
            ):
                raise ValueError()
            dt = datetime.fromisoformat(value.upper()).astimezone(timezone.utc)
            if dt.year < 2:
                raise ValueError()
            return dt.isoformat()
        except (ValueError, OverflowError):
            raise ValueError("Expected an RFC 3339 timestamp") from None


class Page(Filters):
    page: int = Field(ge=1)


class Scroll(Filters):
    cursor: str | None = Field(None, min_length=1, max_length=2048)


def _three_months_before(end):
    year, month = divmod(end.year * 12 + end.month - 4, 12)
    month += 1
    return end.replace(year=year, month=month, day=min(end.day, monthrange(year, month)[1]))


def _window(caller, body):
    scope = [caller.user_id, str(caller.app_id), str(caller.key_id)]
    filters = body.model_dump(exclude={"page", "page_size", "cursor"}, exclude_none=True)
    if isinstance(body, Scroll) and body.cursor:
        try:
            state = signing.loads(body.cursor, key=compat._media_secret(), salt=CURSOR_SALT, max_age=3600)
            if state["scope"] != scope or any(state["filters"].get(k) != v for k, v in filters.items()):
                raise ValueError()
            return state
        except (signing.BadSignature, ValueError, KeyError, TypeError):
            raise compat.native.OpenError(422, "invalid_cursor", "游标已过期或与查询条件不一致") from None
    return {"scope": scope, "filters": filters, "until": datetime.now(timezone.utc).isoformat()}


def _filtered(caller, state):
    filters = state["filters"]
    query = reads.details(caller)
    exact = filters.get("uuid")
    end = datetime.fromisoformat(filters.get("created_before", state["until"]))
    start = datetime.fromisoformat(filters["created_after"]) if "created_after" in filters else None
    if start and start >= end:
        raise compat.native.OpenError(422, "invalid_window", "开始时间必须早于结束时间")
    if exact:
        query = query.filter(**{tasks.NUMBER_LOOKUP: exact})
    else:
        floor = _three_months_before(end)
        start = max(floor, start) if start else floor
    if start:
        query = query.filter(task__created_at__gte=start)
    if not exact or "created_before" in filters:
        query = query.filter(task__created_at__lt=end)
    if "model" in filters:
        query = query.filter(public_model__in=aliases(compat.public_model_id(filters["model"])))
    status = filters.get("status")
    if status == "timeout":
        # Native timeouts are reported as failures, never infer a new terminal state.
        return query.none()
    deleted = Q(snapshot__has_key="_seedance_deleted")
    if status == "deleted":
        query = query.filter(deleted)
    elif status:
        query = reads.filter_status(query.exclude(deleted), STATUSES[status])
    if "last" in state:
        at, pk = state["last"]
        at = datetime.fromisoformat(at)
        query = query.filter(Q(task__created_at__lt=at) | Q(task__created_at=at, pk__lt=UUID(pk)))
    return query.order_by("-task__created_at", "-id")


@django_db_connection
@consistent_billing_read
def history(caller, body: Page | Scroll, base_url: str):
    compat._active_caller(caller)
    state = _window(caller, body)
    size = body.page_size
    page = min(body.page, 100) if isinstance(body, Page) else None
    offset = (page - 1) * size if page else 0
    rows = list(_filtered(caller, state)[offset:offset + size + int(page is None)])
    more = len(rows) > size
    rows = rows[:size]
    outputs = reads.output_files([r for r in rows if "_seedance_deleted" not in r.snapshot], caller)
    items = []
    for row in rows:
        number = tasks.number(row.task)
        item = {"id": number, "model": compat.alias(row.public_model)}
        if "_seedance_deleted" in row.snapshot:
            items.append({**item, "status": "deleted"})
            continue
        urls = [f"{base_url}/media/{number}/{file_id}?token={compat.media_ticket(caller, number, file_id)}"
                for file_id, _ in outputs.get(row.task_id, ())]
        status = reads.public_status(row.task)
        items.append({**item, "status": compat.STATUS[status], "created_at": row.task.created_at,
                      "outputs": urls, "urls": {"get": f"{base_url}/predictions/{number}/result"},
                      "error": "生成失败，请按任务 ID 查询。" if status == "failed" else ""})
    if page:
        return {"page": page, "items": items}
    cursor = None
    if more:
        state["last"] = [rows[-1].task.created_at.isoformat(), str(rows[-1].pk)]
        cursor = signing.dumps(state, key=compat._media_secret(), salt=CURSOR_SALT)
    return {"items": items, "has_more": more, "next_cursor": cursor}
