"""Standalone admission microbenchmark. Only runs against its own private Unix socket.

From hispeed/, put the desired PostgreSQL binaries on PATH, then run
.venv/bin/python -m applications.hidata_backend.hidata_common_backend.tests.check_admission_postgres
"""
from argparse import ArgumentParser
from contextlib import closing
from datetime import timedelta
import json
import os
from pathlib import Path
import statistics
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[4]
DDL = ROOT / "database/upgrades/20261213_hispeed_capacity.sql"


def benchmark(socket, rows, active, recent):
    from scripts.test import env
    os.environ.clear()
    os.environ.update(env, DATABASE_HOST=socket, DATABASE_NAME="postgres",
                      DATABASE_USER="admission_test", DATABASE_PORT="55462")
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from django.db import OperationalError, connection, transaction
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenApplication, OpenApiKey, OpenApiKeyBudget, OpenGeneration)
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_limits import enforce_submission_limits
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_operations import KEY

    def migrate(expect=None):
        result = subprocess.run(["psql", "-X", "-h", socket, "-p", "55462", "-U", "admission_test",
                                 "-d", "postgres", "-f", DDL], capture_output=True, text=True)
        if expect:
            assert result.returncode and expect in result.stderr, result.stderr
        else:
            result.check_returncode()

    if connection.settings_dict["HOST"] != socket:
        raise RuntimeError("Only the temporary Unix socket may be used")
    with connection.cursor() as cursor:
        cursor.execute("SHOW data_directory")
        if Path(cursor.fetchone()[0]).resolve() != Path(socket, "db").resolve():
            raise RuntimeError("Not a disposable cluster")
        cursor.execute("CREATE SCHEMA hidata_common")
        with connection.schema_editor() as editor:
            for model in (User, SystemConfig, AiProvider, AiModel, GenerateTask, OpenApplication,
                          OpenApiKeyBudget, OpenApiKey, OpenGeneration):
                editor.create_model(model)
        migrate("schema marker required")
        cursor.execute("CREATE TABLE public.hispeed_schema_version(version integer primary key)")
        cursor.execute("INSERT INTO public.hispeed_schema_version VALUES(2)")
        migrate("Expected standalone")
        cursor.execute("UPDATE public.hispeed_schema_version SET version=1")
        cursor.execute("CREATE INDEX ix_hispeed_task_created ON generate_tasks(status)")
        migrate("conflicting capacity index")
        cursor.execute("DROP INDEX ix_hispeed_task_created")
        owner = User.objects.create(account="offline")
        app = OpenApplication.objects.create(owner=owner, name="offline")
        caller = SimpleNamespace(user_id=owner.pk, app_id=app.pk)
        SystemConfig.objects.create(config_key=KEY, config_value={
            "default_tier": "local", "tiers": [{"id": "local", "name": "Local",
                "application_concurrency": 10000, "account_concurrency": 10000, "submissions_per_minute": 10000}],
        })
        # One hot application. Keep half of the recent tasks active, and
        # include long-running videos outside the 60-second window.
        first_active = recent // 2 + 1
        last_active = first_active + active - 1
        anchor = timezone.now()
        cursor.execute("""
            INSERT INTO generate_tasks (task_id, user_id, task_type, status, progress, params, input_files,
                result_summary, pricing_snapshot, quoted_point, cost_point, dispatch_status,
                dispatch_attempts, submitted_at, created_at, updated_at, finished_at)
            SELECT 'GT' || n, %s, 'text_to_video', CASE WHEN n BETWEEN %s AND %s THEN 'processing'
                ELSE 'success' END, 0, '{}', '[]', '{}', '{}', 100, 0, 'published', 1, at, at, at,
                CASE WHEN n NOT BETWEEN %s AND %s THEN at END
            FROM (SELECT n, %s - (CASE WHEN n <= %s THEN (n - 1) * 60 / %s ELSE n - %s + 59 END)
                    * interval '1 second' AS at FROM generate_series(%s, 1, -1) n) AS t
        """, [owner.pk, first_active, last_active, first_active, last_active, anchor, recent, recent, recent, rows])
        cursor.execute("""
            INSERT INTO open_generations (id, application_id, task_id, public_model, source,
                idempotency_digest, request_hash, snapshot, created_at)
            SELECT gen_random_uuid(), %s, id, 'doubao-seedance-2-5-260628', 'api',
                md5(task_id), md5(task_id), '{}', created_at FROM generate_tasks
        """, [app.pk])
        cursor.execute("ANALYZE")
        oldest = anchor - timedelta(seconds=(recent - 1) * 60 // recent)

        def profile():
            statements = []

            def capture(execute, sql, params, many, context):
                if "open_generations" in sql:
                    statements.append((sql, params))
                return execute(sql, params, many, context)

            with transaction.atomic(), connection.execute_wrapper(capture), patch.object(timezone, "now", return_value=anchor):
                enforce_submission_limits(caller)
                # The existence check must still lock the user until commit.
                with closing(connection.copy()) as other, other.cursor() as contender:
                    try:
                        contender.execute("SELECT id FROM users WHERE id=%s FOR UPDATE NOWAIT", [owner.pk])
                    except OperationalError as error:
                        cause = error.__cause__
                        assert getattr(cause, "sqlstate", getattr(cause, "pgcode", None)) == "55P03"
                    else:
                        raise AssertionError("Second writer acquired the owner lock")
            assert len(statements) == 1
            sql, params = statements[0]
            elapsed = []
            for _ in range(10):
                started = perf_counter()
                cursor.execute(sql, params)
                counts = cursor.fetchone()
                elapsed.append((perf_counter() - started) * 1000)
                assert counts == (recent, oldest, active, active), counts
            cursor.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params)
            plan = cursor.fetchone()[0][0]["Plan"]
            return {"median_ms": round(statistics.median(elapsed), 3), "shared_blocks":
                    plan["Shared Hit Blocks"] + plan["Shared Read Blocks"],
                    "uses_created_index": "ix_hispeed_task_created" in json.dumps(plan)}

        before = profile()
        migrate()
        migrate()
        after = profile()
        cursor.execute("SELECT pg_relation_size('ix_hispeed_task_created'), pg_relation_size('ix_hispeed_task_finished')")
        print(json.dumps({"pg": connection.pg_version, "rows": rows, "active": active, "recent": recent,
                          "before": before, "after": after, "index_bytes": cursor.fetchone()}))
        cursor.execute("DROP INDEX CONCURRENTLY ix_hispeed_task_finished")
        cursor.execute("DROP INDEX CONCURRENTLY ix_hispeed_task_created")
    connection.close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=300000)
    parser.add_argument("--active", type=int, default=240)
    parser.add_argument("--recent", type=int, default=60)
    args = parser.parse_args()
    if not 10000 <= args.rows <= 3000000:
        parser.error("Choose 10,000 to 3,000,000 rows")
    if not (0 < args.recent <= args.active < 10000) or args.active + args.recent // 2 > args.rows:
        parser.error("Require 0 < recent <= active < 10000 with room for the completed rows")
    for key in list(os.environ):
        if key.startswith("PG"):
            del os.environ[key]
    with TemporaryDirectory(prefix="hs-admission-", dir="/tmp") as directory:
        cluster = Path(directory, "db")
        subprocess.run(["initdb", "-D", cluster, "-U", "admission_test", "-A", "trust", "--no-locale",
                        "-E", "UTF8"], stdout=subprocess.DEVNULL, check=True)
        ctl = ["pg_ctl", "-D", cluster, "-w", "-s"]
        subprocess.run([*ctl, "-l", directory + "/pg.log", "-o",
                        f"-k {directory} -p 55462 -c listen_addresses='' -c unix_socket_permissions=0700",
                        "start"], check=True)
        try:
            benchmark(directory, args.rows, args.active, args.recent)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)
