"""Compile the fixed PostgreSQL polling query once. No request data is cached."""
from enum import Enum, auto
from functools import cache
import json
from types import SimpleNamespace

from django.contrib.postgres.aggregates import JSONBAgg
from django.db import connection
from django.db.models import Case, F, JSONField, OuterRef, Subquery, When
from django.db.models.expressions import RawSQL
from django.db.models.functions import JSONArray

from ..model.generation_model import GenerateTaskOutput
from ..model.open_platform_model import OpenGeneration
from . import open_task_contract as tasks


class _Bind(Enum):
    APP = auto()
    USER = auto()
    NUMBER = auto()
    FILE = auto()


def _outputs(query, value):
    return Subquery(query.values("task_id").annotate(
        items=JSONBAgg(value, order_by=("sort_order", "id"))).values("items"))


def _project(query):
    """Keep private receipts and terminal provider responses out of the result set."""
    owned = GenerateTaskOutput.objects.filter(task_id=OuterRef("task_id"), user_id=OuterRef("task__user_id"))
    files = owned.filter(output_type__in=("image", "audio", "video"), file__file_type=F("output_type"),
                         file__user_id=OuterRef("task__user_id"), file__status=1)
    return query.values(
        "application_id", "task_id", "public_model", "source", "snapshot", "task__user_id",
        "task__model__code", tasks.NUMBER_LOOKUP, "task__task_type", "task__prompt", "task__status",
        "task__provider_task_id", "task__error_code", "task__error_message", "task__quoted_point",
        "task__cost_point", "task__created_at", "task__finished_at",
        checkpoint=Case(When(task__status__in=("pending", "processing", "failed"),
                             then=F(f"task__{tasks.JOB_FIELD}")), output_field=JSONField()),
        commercial_source=F("task__pricing_snapshot__commercial__source"),
        capped=F("task__pricing_snapshot__settlement_result__capped_at_quote"),
        files=Case(When(task__status="success", then=_outputs(files, JSONArray("file_id", "output_type")))),
        texts=Case(When(task__status="success", task__task_type="text_to_text",
                        then=_outputs(owned.filter(output_type="text"), "content"))),
    )


def _unpack(data):
    # Django's PostgreSQL driver leaves jsonb decoding to JSONField.
    for name in ("snapshot", "checkpoint", "commercial_source", "capped", "files", "texts"):
        if data[name] is not None:
            data[name] = json.loads(data[name])
    fields = {key.removeprefix("task__"): value for key, value in data.items() if key.startswith("task__")}
    fields["model"] = SimpleNamespace(code=fields.pop("model__code"))
    fields[tasks.JOB_FIELD] = data["checkpoint"]
    fields["pricing_snapshot"] = {"commercial": {"source": data["commercial_source"]},
                                  "settlement_result": {"capped_at_quote": data["capped"]}}
    task = SimpleNamespace(pk=data["task_id"], **fields)
    return SimpleNamespace(task=task, task_id=data["task_id"], application_id=data["application_id"],
                           public_model=data["public_model"], source=data["source"], snapshot=data["snapshot"],
                           files=data["files"] or [], texts=[{"content": value} for value in data["texts"] or []])


@cache
def _statement(detail, status, archived, search):
    from .open_generation_reads import filter_history

    # Only the finite set of API status/archive variants is compiled. User, app,
    # task number and pagination values are always parameters of the current read.
    query = OpenGeneration.objects.filter(
        application_id=RawSQL("%s", (_Bind.APP,)), task__user_id=RawSQL("%s", (_Bind.USER,)))
    if detail:
        query = query.filter(**{tasks.NUMBER_LOOKUP: RawSQL("%s", (_Bind.NUMBER,))})
    else:
        if search:
            # Let the ORM escape LIKE metacharacters for the bound expression.
            query = query.filter(**{tasks.NUMBER_LOOKUP + "__icontains": RawSQL("%s::text", (_Bind.NUMBER,))})
        query = filter_history(query, status, archived).order_by("-created_at", "-id")
    return _project(query).query.sql_with_params()


def fetch(caller, *, number=None, status=None, archived=None, limit=None, offset=None):
    detail = limit is None
    sql, params = _statement(detail, status, archived, bool(number) and not detail)
    values = {_Bind.APP: caller.app_id, _Bind.USER: caller.user_id, _Bind.NUMBER: number}
    bound = [values[p] if isinstance(p, _Bind) else p for p in params]
    if not detail:
        sql += " LIMIT %s OFFSET %s"
        bound.extend((limit, offset))
    with connection.cursor() as cursor:
        cursor.execute(sql, bound)
        names = [col[0] for col in cursor.description]
        rows = cursor.fetchall()
    return [_unpack(dict(zip(names, row))) for row in rows]


@cache
def _file_statement():
    from .open_generation_reads import download_query

    def bind(field):
        return RawSQL("%s", (field,))

    identity = SimpleNamespace(app_id=bind(_Bind.APP), user_id=bind(_Bind.USER), scope=None)
    return download_query(identity, bind(_Bind.NUMBER), bind(_Bind.FILE)).query.sql_with_params()


def fetch_file(caller, number, file_id):
    from ..model.files_model import File

    sql, params = _file_statement()
    values = {_Bind.APP: caller.app_id, _Bind.USER: caller.user_id, _Bind.NUMBER: number, _Bind.FILE: file_id}
    bound = [values[p] if isinstance(p, _Bind) else p for p in params]
    return next(iter(File.objects.raw(sql, bound)), None)
