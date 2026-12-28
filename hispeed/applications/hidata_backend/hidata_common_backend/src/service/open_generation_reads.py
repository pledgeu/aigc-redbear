"""Application-scoped task views shared by history, polling and callbacks."""
from django.db import connection
from django.db.models import BooleanField, Exists, F, Func, OuterRef, Q

from ..model.generation_model import GenerateTaskOutput
from ..model.open_platform_model import OpenGeneration
from ..utils.exception import BusinessException
from . import open_task_contract as tasks, open_inference_access as access
from .billing_read_snapshot import consistent_billing_read
from .open_platform_errors import OpenError, missing
from .open_platform_pricing import SOURCE
from .seedance_public import aliases, model_id as public_model_id


STATUSES = {
    "pending": "queued", "processing": "running", "success": "succeeded",
    "failed": "failed", "cancelled": "cancelled",
}


def scoped(caller):
    return access.restrict(caller, OpenGeneration.objects.filter(application_id=caller.app_id, task__user_id=caller.user_id))


def details(caller):
    # Keep the projection local to read paths. Archive and cancellation must
    # still load and lock mutable records independently of these joins.
    return scoped(caller).select_related("task__model").only(
        "application_id", "task__user_id", "public_model", "source", "snapshot", "task__model__code", tasks.NUMBER_LOOKUP,
        "task__task_type", "task__prompt", "task__status", "task__provider_task_id",
        f"task__{tasks.JOB_FIELD}", "task__error_code", "task__error_message",
        "task__quoted_point", "task__cost_point", "task__pricing_snapshot",
        "task__created_at", "task__finished_at",
    )


def output_files(rows, caller):
    ids = [row.task_id for row in rows if row.task.status == "success"]
    outputs: dict[int, list[tuple[int, str]]] = {}
    if ids:
        owned = GenerateTaskOutput.objects.filter(
            task_id__in=ids, user_id=caller.user_id, output_type__in=("image", "audio", "video"),
            file__file_type=F("output_type"), file__user_id=caller.user_id, file__status=1,
        )
        for item in owned.order_by("sort_order", "id").values("task_id", "file_id", "output_type"):
            outputs.setdefault(item["task_id"], []).append((item["file_id"], item["output_type"]))
    return outputs


def _text_by_task(records, user_id):
    ids = [task.pk for task in records if task.status == "success" and task.task_type == "text_to_text"]
    outputs: dict[int, list[dict[str, str]]] = {}
    if ids:
        owned = GenerateTaskOutput.objects.filter(task_id__in=ids, user_id=user_id, output_type="text")
        for pk, content in owned.order_by("sort_order", "id").values_list("task_id", "content"):
            outputs.setdefault(pk, []).append({"content": content})
    return outputs


def text_outputs(task, user_id):
    return _text_by_task([task], user_id).get(task.pk, [])


def billing(task):
    snapshot = task.pricing_snapshot or {}
    if snapshot.get("commercial", {}).get("source") not in {"hispeed_supplier_original", SOURCE}:
        return None
    return {
        "settled": task.status in {"success", "failed", "cancelled"},
        "capped_at_quote": bool(snapshot.get("settlement_result", {}).get("capped_at_quote", False)),
    }


class _ProviderResultIsObject(Func):
    """Inspect the same JSON path as public_status, including empty objects."""
    output_field = BooleanField()
    template = f"(jsonb_typeof(%(expressions)s -> '{tasks.JOB_KEY}' -> '{tasks.RESULT_KEY}') = 'object')"

    def as_sqlite(self, compiler, connection, **extra_context):
        return super().as_sql(
            compiler, connection,
            template=f"(JSON_TYPE(%(expressions)s, '$.{tasks.JOB_KEY}.{tasks.RESULT_KEY}') = 'object')",
            **extra_context,
        )


def public_status(task):
    if task.status != "pending":
        return STATUSES[task.status]
    job = tasks.job(task)
    if job.get("reconciliation_manual_required"):
        return "queued"
    # A pending task can already be polling a paid supplier job.
    accepted = task.provider_task_id or job.get("provider_task_id")
    completed = job.get("phase") == "completed" and isinstance(job.get(tasks.RESULT_KEY), dict)
    return "running" if accepted or completed else "queued"


def filter_status(query, status):
    if not status:
        return query
    if status not in {"queued", "running"}:
        return query.filter(task__status=next(key for key, value in STATUSES.items() if value == status))

    query = query.alias(
        _manual=F(f"{tasks.JOB_LOOKUP}__reconciliation_manual_required"),
        _upstream=F(f"{tasks.JOB_LOOKUP}__provider_task_id"),
        _phase=F(f"{tasks.JOB_LOOKUP}__phase"),
        _result_is_object=_ProviderResultIsObject(f"task__{tasks.JOB_FIELD}"),
    )
    not_manual = Q(_manual__isnull=True) | Q(_manual=False) | Q(_manual=None)
    accepted = (
        (Q(task__provider_task_id__isnull=False) & ~Q(task__provider_task_id=""))
        | (Q(_upstream__isnull=False) & ~Q(_upstream="") & ~Q(_upstream=None))
    )
    completed = Q(_phase="completed", _result_is_object=True)
    pending_running = Q(task__status="pending") & not_manual & (accepted | completed)
    if status == "running":
        return query.filter(Q(task__status="processing") | pending_running)
    # Subquery exclusion preserves missing JSON keys and SQL NULLs.
    running_ids = query.filter(pending_running).values("pk")
    return query.filter(task__status="pending").exclude(pk__in=running_ids)


def reconciliation_required(task):
    return task.status in {"pending", "processing"} and (
        tasks.job(task).get("reconciliation_required") is True
        or task.error_code in {"PROVIDER_RECONCILIATION_REQUIRED", "PROVIDER_SUBMISSION_UNKNOWN"}
    )


def describe(row, caller, file_ids, *, texts=None):
    task = row.task
    job = tasks.job(task)
    reconciliation = reconciliation_required(task)
    number = tasks.number(task)
    status_url = f"{caller.base}/generations/{number}"
    error = None
    if task.status == "failed":
        error = {"code": "generation_failed", "message": "生成失败，请按任务 ID 查询或联系支持。", "retryable": False}
        if getattr(task.model, "code", None) == "dreamkey-seedance-2-5":
            from .dreamkey_service import public_error
            error = public_error(task)
    snapshot = row.snapshot or {}
    return {
        "task_id": number, "model": public_model_id(row.public_model), "source": row.source,
        "prompt": task.prompt, "parameters": snapshot.get("parameters", {}),
        "task_type": snapshot.get("task_type", task.task_type), "input_files": snapshot.get("input_files", []),
        "status": public_status(task), "charged_points": task.cost_point, "quoted_points": task.quoted_point,
        "reconciliation_required": reconciliation,
        "reconciliation_manual_required": reconciliation and (
            job.get("reconciliation_manual_required") is True or task.error_code == "PROVIDER_SUBMISSION_UNKNOWN"
        ),
        "created_at": task.created_at, "finished_at": task.finished_at, "error": error, "status_url": status_url,
        "archived": bool(snapshot.get("_console_archived", False)),
        "outputs": [{"file_id": pk, "type": kind, "url": f"{status_url}/outputs/{pk}"} for pk, kind in file_ids],
        "text_outputs": text_outputs(task, caller.user_id) if texts is None else texts,
        "billing": billing(task),
    }


def _fixed_query(caller):
    # Restricted credentials always use the live model filter from access.restrict.
    scope = getattr(caller, "scope", None)
    return connection.vendor == "postgresql" and (scope is None or scope.models is None)


def download_query(caller, number, file_id):
    from ..model.files_model import File

    # Validate the task, output and file in a single snapshot without
    # fetching the original prompt, private receipts or sibling outputs.
    owned = scoped(caller).filter(task__status="success", **{tasks.NUMBER_LOOKUP: number})
    output = GenerateTaskOutput.objects.filter(
        task_id__in=owned.values("task_id"), user_id=caller.user_id,
        file_id=OuterRef("pk"), output_type=OuterRef("file_type"),
    )
    return File.objects.filter(Exists(output), pk=file_id, user_id=caller.user_id,
                               status=1, file_type__in=("image", "audio", "video"))


def download_file(caller, number, file_id):
    if not 0 < file_id <= 2**63 - 1:
        raise missing()
    if _fixed_query(caller):
        from .open_generation_poll import fetch_file
        record = fetch_file(caller, number, file_id)
    else:
        record = download_query(caller, number, file_id).first()
    if record is None:
        raise missing()
    return record


def poll(caller, number):
    if _fixed_query(caller):
        from .open_generation_poll import fetch
        rows = fetch(caller, number=number)
        if not rows:
            raise missing()
        return _projected_one(rows[0], caller)
    row = details(caller).filter(**{tasks.NUMBER_LOOKUP: number}).first()
    if not row:
        raise missing()
    return one(row, caller)


def _require_owner(row, caller):
    # Idempotent replays may arrive directly from the application/key unique index,
    # bypassing scoped(). Never render a detached or inconsistent historical row.
    if (str(row.application_id) != str(caller.app_id) or not row.task_id or row.task.user_id != caller.user_id
            or not access.allowed(caller, row.public_model)):
        raise BusinessException("资源不存在", 404)


def one(row, caller):
    _require_owner(row, caller)
    return describe(row, caller, output_files([row], caller).get(row.task_id, []))


def _projected_one(row, caller):
    _require_owner(row, caller)
    return describe(row, caller, row.files, texts=row.texts)


def filter_history(query, status, archived):
    query = filter_status(query, status)
    if archived is True:
        return query.filter(snapshot___console_archived=True)
    if archived is False:
        return query.filter(Q(snapshot___console_archived=False) | ~Q(snapshot__has_key="_console_archived"))
    return query


@consistent_billing_read
def history(caller, *, limit, offset, model_id=None, status=None, source=None, task_id=None, archived=None):
    if not 0 <= offset <= 2**63 - 1:
        raise OpenError(422, "invalid_offset", "分页偏移量超出范围")
    def filtered():
        query = filter_history(details(caller), status, archived)
        if model_id:
            query = query.filter(public_model__in=aliases(model_id))
        if source:
            query = query.filter(source=source)
        if task_id:
            query = query.filter(**{f"{tasks.NUMBER_LOOKUP}__icontains": task_id})
        return query

    if _fixed_query(caller) and not (model_id or source):
        from .open_generation_poll import fetch
        # Look one row ahead for searches that fill exactly one page. A
        # matching task number commonly returns exactly one result.
        size = limit + 1 if task_id else limit
        rows = fetch(caller, number=task_id, status=status, archived=archived, limit=size, offset=offset)
        items = [_projected_one(row, caller) for row in rows[:limit]]
        if len(rows) < size and (not offset or rows):
            return {"items": items, "total": offset + len(items)}
        return {"items": items, "total": filtered().count()}
    else:
        query = filtered()
        page = query.order_by("-created_at", "-id")[offset:offset + limit]
        items = _page_items(list(page), caller)
    # A short non-empty page identifies the exact end in this transaction's snapshot.
    total = offset + len(items) if len(items) < limit and (not offset or items) else query.count()
    return {"items": items, "total": total}


def _page_items(rows, caller):
    outputs = output_files(rows, caller)
    texts = _text_by_task((row.task for row in rows), caller.user_id)
    return [describe(row, caller, outputs.get(row.task_id, []), texts=texts.get(row.task_id, [])) for row in rows]
