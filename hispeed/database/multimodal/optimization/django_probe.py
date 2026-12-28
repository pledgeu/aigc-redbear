"""Integration checks for benchmark.py's disposable database, never an application database."""

import json
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import django
from django.conf import settings
from django.db import connection, transaction

from database.multimodal.optimization.django_indexes import index_definitions


def _fingerprints():
    # Always ask for the fully qualified table name in pg_get_indexdef.
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET LOCAL search_path=pg_catalog,pg_temp")
        cur.execute(
            """
            SELECT indexname, indexdef FROM pg_indexes
            WHERE schemaname='hidata_common' AND indexname IN (%s,%s)
        """,
            [idx.name for _, idx in index_definitions()],
        )
        return dict(cur.fetchall())


def setup_empty(base, database, owner, port):
    """Use the private socket of the fresh cluster created in benchmark.run_lab()."""
    if (
        settings.configured
        or not base.name.startswith("hsmm-opt-")
        or not database.startswith("hsmm_lab_opt_")
    ):
        raise RuntimeError("Expected a fresh standalone benchmark process")
    settings.configure(
        INSTALLED_APPS=["django.contrib.contenttypes"],
        USE_TZ=True,
        TIME_ZONE="UTC",
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": database,
                "HOST": str(base),
                "USER": owner,
                "PORT": port,
                "OPTIONS": {
                    "options": "-c search_path=hidata_common,hidata_ai,public -c statement_timeout=30000"
                },
            }
        },
    )
    django.setup()
    with connection.cursor() as cur:
        cur.execute("""
            SELECT current_setting('data_directory'), current_setting('listen_addresses'),
                   inet_server_addr(), current_database(), current_user,
                   obj_description('public.hispeed_schema_version'::regclass,'pg_class'),
                   EXISTS(SELECT FROM hidata_common.open_generations),
                   EXISTS(SELECT FROM hidata_common.open_webhook_deliveries)
        """)
        directory, *actual = cur.fetchone()
        if Path(directory).resolve() != (base / "data").resolve() or actual != [
            "",
            None,
            database,
            owner,
            "Disposable hsmm_lab fixture only. Never serve traffic.",
            False,
            False,
        ]:
            raise RuntimeError("The ORM probe requires its own empty benchmark database")
    with transaction.atomic():
        with connection.schema_editor() as editor:
            for model, index in index_definitions():
                if len(index.name) > index.max_name_length:
                    raise RuntimeError("Django rejects this index name")
                editor.add_index(model, index)
        definitions = _fingerprints()
        transaction.set_rollback(True)
    if len(definitions) != 2 or _fingerprints():
        raise RuntimeError("Expected two index declarations and a clean rollback")
    return definitions


def _used_indexes(plan):
    if "Index Name" in plan:
        yield plan["Index Name"]
    for child in plan.get("Plans", ()):
        yield from _used_indexes(child)


def _observe(active, show_plans):
    from applications.hidata_backend.hidata_common_backend.src.service import (
        open_generation_reads as reads,
    )
    from applications.hidata_backend.hidata_common_backend.src.service import (
        open_webhook_service as hooks,
    )

    captured = {}

    def record(execute, sql, params, many, context):
        if sql.startswith("SELECT ") and " ORDER BY " in sql and " LIMIT " in sql:
            for model, index in index_definitions():
                if f'FROM "{model._meta.db_table}"' in sql:
                    if index.name in captured:
                        raise RuntimeError("More than one page query for the same table")
                    captured[index.name] = sql, params
        return execute(sql, params, many, context)

    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SELECT md5('app')::uuid")
        caller = SimpleNamespace(app_id=cur.fetchone()[0], user_id=1, base="/api/open/v1", scope=None)
        deliveries = []
        # Let sweep() choose real IDs, but intercept the writes and never dispatch a message.
        with (
            connection.execute_wrapper(record),
            patch.object(hooks, "_materialize", deliveries.append),
            patch.object(hooks, "_reserve_batch", return_value=[]),
        ):
            history = reads.history(caller, model_id="image-43", limit=20, offset=0)
            hooks.sweep(None, batch_size=100, applications_only=True)
        if (len(captured), len(history["items"]), history["total"], len(deliveries)) != (2, 20, 500, 100):
            raise RuntimeError("Unexpected service query shape or fixture result")
        for name, (query, params) in captured.items():
            reports = []
            for _ in range(3):
                cur.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, params)
                report = cur.fetchone()[0][0]
                if (name in set(_used_indexes(report["Plan"]))) != (name in active):
                    raise RuntimeError(f"Unexpected access path for {name}: {report!r}")
                reports.append(report)
            report = sorted(reports, key=lambda r: r["Execution Time"])[1]
            plan = report["Plan"]
            blocks = plan["Shared Hit Blocks"] + plan["Shared Read Blocks"]
            print(
                f"ORM {name}: active={name in active}, {report['Execution Time']:.3f} ms, {blocks} shared blocks"
            )
            if show_plans:
                print(json.dumps(report, indent=2))
    return history, deliveries


def _wal_bytes():
    """Isolate the extra WAL for these indexes using logged, schema-identical insert targets."""
    measurements = {}
    with transaction.atomic(), connection.cursor() as cur:
        for model, index in index_definitions():
            table = model._meta.db_table
            webhook = table == "open_webhook_deliveries"
            predicate = "WHERE status='awaiting'" if webhook else ""
            # LIKE INCLUDING INDEXES keeps all old indexes as well. No FKs, triggers or production writes.
            cur.execute(
                f"CREATE TEMP TABLE sample AS SELECT * FROM hidata_common.{table} {predicate} ORDER BY id LIMIT 5000"
            )
            cur.execute(f"CREATE TABLE public.write_probe (LIKE hidata_common.{table} INCLUDING INDEXES)")
            operations = {"insert": "INSERT INTO public.write_probe SELECT * FROM sample"}
            if webhook:
                operations["transition"] = (
                    "UPDATE public.write_probe SET status='pending' WHERE status='awaiting'"
                )
            samples = {k: [] for k in operations}
            for _ in range(3):
                cur.execute("TRUNCATE public.write_probe")
                for label, statement in operations.items():
                    cur.execute(f"EXPLAIN (ANALYZE, WAL, BUFFERS, FORMAT JSON) {statement} RETURNING id")
                    plan = cur.fetchone()[0][0]["Plan"]
                    if plan["Actual Rows"] != 5000:
                        raise RuntimeError(f"Expected 5000 changes for {label}")
                    samples[label].append(int(plan["WAL Bytes"]))
            for label, values in samples.items():
                measurements[f"{index.name}.{label}"] = median(values)
            cur.execute("DROP TABLE public.write_probe, pg_temp.sample")
        transaction.set_rollback(True)
    return measurements


def check_pair(script, definitions, show_plans):
    before = _observe({}, show_plans)
    wal = _wal_bytes()
    tags = {target: uuid4() for target in ("history", "webhook")}
    for target, tag in tags.items():
        script("apply", target, tag)
    if _fingerprints() != definitions:
        raise RuntimeError("Django schema_editor and concurrent SQL produced different indexes")
    if _observe(definitions, show_plans) != before:
        raise RuntimeError("The indexed service results changed")
    indexed = _wal_bytes()
    for operation in wal:
        print(f"WAL {operation} (5000 rows): {wal[operation]} -> {indexed[operation]} bytes")
    for target, (_, removed) in zip(tags, index_definitions(), strict=True):
        script("rollback", target, tags[target])
        remaining = {name: ddl for name, ddl in definitions.items() if name != removed.name}
        if _fingerprints() != remaining or _observe(remaining, False) != before:
            raise RuntimeError(f"Unexpected state after rolling back {target}")
        tags[target] = uuid4()
        script("apply", target, tags[target])
    for target, tag in tags.items():
        script("rollback", target, tag)
    if _fingerprints():
        raise RuntimeError("Unexpected indexes after both rollbacks")
    print("PASS Django declarations, history and sweep results, plans and independent rollback")
