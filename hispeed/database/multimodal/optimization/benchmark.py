"""Generate EXPLAIN comparisons in a fresh, socket-only PostgreSQL cluster. No DSN accepted."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from uuid import uuid4

HERE = Path(__file__).resolve().parent
QUERIES = {
    # open_generation_reads.details/history, ordinary model with a single stored alias.
    "history": """
        SELECT g.id, g.application_id, g.public_model, g.source, g.snapshot, t.id, t.user_id,
               m.code, t.task_id, t.task_type, t.prompt, t.status, t.provider_task_id,
               t.result_summary, t.error_code, t.error_message, t.quoted_point, t.cost_point,
               t.pricing_snapshot, t.created_at, t.finished_at
        FROM hidata_common.open_generations g
        JOIN hidata_common.generate_tasks t ON t.id = g.task_id
        LEFT JOIN hidata_common.ai_models m ON m.id = t.model_id
        WHERE g.application_id = md5('app')::uuid AND t.user_id = 1 AND g.public_model IN ('image-43')
        ORDER BY g.created_at DESC, g.id DESC LIMIT 20""",
    # open_webhook_service.sweep, upstream terminal tasks only.
    "webhook": """
        SELECT d.id FROM hidata_common.open_webhook_deliveries d
        JOIN hidata_common.open_generations g ON g.id = d.generation_id
        JOIN hidata_common.generate_tasks t ON t.id = g.task_id
        WHERE d.status = 'awaiting' AND t.status IN ('success','failed','cancelled')
        ORDER BY d.created_at LIMIT 100""",
}


def run_lab(bindir, show_plans, orm=False):
    base = Path(tempfile.mkdtemp(prefix="hsmm-opt-", dir="/tmp"))
    data = base / "data"
    database = "hsmm_lab_opt_" + uuid4().hex[:12]
    owner = "hsmm_lab_owner"
    connection = ["-h", str(base), "-p", "55621", "-U", owner]
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "LC_ALL": "C", "HOME": str(base), "PGPASSFILE": "/dev/null"}

    def run(tool, *args, expect_error=None):
        proc = subprocess.run([bindir / tool, *args], env=env, capture_output=True, text=True)
        if expect_error is not None:
            if proc.returncode == 0 or expect_error not in proc.stderr:
                raise RuntimeError(f"Missing expected refusal {expect_error!r}. {proc.stderr}")
        elif proc.returncode:
            raise RuntimeError(f"{tool}: {proc.stderr} {proc.stdout}")
        return proc.stdout.strip()

    def sql(*args, expect_error=None):
        return run(
            "psql",
            "-XqAt",
            *connection,
            "-d",
            database,
            "-v",
            "ON_ERROR_STOP=1",
            *args,
            expect_error=expect_error,
        )

    def script(action, target, tag, expected_db=database, refusal=None):
        return sql(
            "-v",
            f"hsmm_target={target}",
            "-v",
            f"hsmm_run={tag}",
            "-v",
            f"hsmm_database={expected_db}",
            "-f",
            HERE / f"{action}.sql",
            expect_error=refusal,
        )

    def measure(label):
        query = QUERIES[label]
        rows = sql("-c", query)  # One warmup, also used for result equality.
        if len(rows.splitlines()) != (20 if label == "history" else 100):
            raise RuntimeError(f"Unexpected result count for {label}")
        reports = [
            json.loads(sql("-c", "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query))[0] for _ in range(3)
        ]
        report = sorted(reports, key=lambda x: x["Execution Time"])[1]
        plan = report["Plan"]
        blocks = plan["Shared Hit Blocks"] + plan["Shared Read Blocks"]
        elapsed = median(r["Execution Time"] for r in reports)
        print(f"{label}: {elapsed:.3f} ms, {blocks} shared blocks, {plan['Actual Rows']} rows")
        if show_plans:
            print(json.dumps(report, indent=2))
        return rows

    try:
        print(run("postgres", "--version"))
        run(
            "initdb",
            "--no-locale",
            "-E",
            "UTF8",
            "-D",
            data,
            "-U",
            owner,
            "--auth-local=trust",
            "--auth-host=reject",
        )
        run(
            "pg_ctl",
            "-D",
            data,
            "-l",
            base / "log",
            "-w",
            "start",
            "-o",
            f"-h '' -k {base} -p 55621 -c unix_socket_permissions=0700",
        )
        run("createdb", *connection, database)
        sql("-f", HERE.parent / "00_baseline.sql")
        if orm:
            # Never load an application database configuration. The probe binds Django
            # explicitly to this process's private PostgreSQL socket.
            sys.path.insert(0, str(HERE.parents[2]))
            from database.multimodal.optimization import django_probe

            definitions = django_probe.setup_empty(base, database, owner, "55621")
        sql("-f", HERE / "_fixture.sql")
        if orm:
            try:
                django_probe.check_pair(script, definitions, show_plans)
            finally:
                django_probe.connection.close()
        tag = uuid4()
        script("apply", "history", tag, expected_db="another_database", refusal="Expected named writable")
        for target in QUERIES:
            print(f"--- {target} before / after ---")
            before = measure(target)
            print(script("apply", target, tag))
            after = measure(target)
            if before != after:
                raise RuntimeError(f"Different result after adding index for {target}")
            script("apply", target, uuid4())  # Neither rebuild nor appropriate a pre-existing index.
            script("rollback", target, uuid4(), refusal="mismatched run marker")
            script("rollback", target, tag)
            script("rollback", target, tag)
        if sql("-c", "SELECT count(*) FROM pg_indexes WHERE indexname LIKE 'ix_hsmm_%'") != "0":
            raise RuntimeError("Rollback left unexpected indexes")
        # End-of-life fault injection only in our disposable cluster.
        sql(
            "-c",
            "CREATE INDEX ix_hsmm_generation_model_history ON hidata_common.open_generations (public_model)",
        )
        for action in ("apply", "rollback"):
            script(action, "history", tag, refusal="Name collision")
        # A matching index under another name is never replaced or marked.
        sql(
            "-c",
            """CREATE INDEX synthetic_existing ON hidata_common.open_webhook_deliveries
                     (created_at) INCLUDE (id, generation_id) WHERE status = 'awaiting'""",
        )
        script("apply", "webhook", tag)
        if sql("-c", "SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_hsmm_hook_awaiting'") != "0":
            raise RuntimeError("Equivalent index was duplicated")
        sql("-c", "ALTER INDEX hidata_common.synthetic_existing RENAME TO ix_hsmm_hook_awaiting")
        script("apply", "webhook", tag)
        script("rollback", "webhook", tag, refusal="mismatched run marker")
        sql("-c", "UPDATE public.hispeed_schema_version SET version = 2")
        script("apply", "webhook", tag, refusal="Expected standalone v1")
        print(
            "Checks passed: equal results, replay, rollback, existing indexes, wrong database/run/version and conflicting definition."
        )
    finally:
        if (data / "postmaster.pid").exists():
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
        shutil.rmtree(base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bindir", type=Path, required=True, help="Path to the PostgreSQL 16+ server binaries"
    )
    parser.add_argument(
        "--plans", action="store_true", help="Also print the median EXPLAIN JSON for each case"
    )
    parser.add_argument(
        "--orm", action="store_true", help="Check actual Django reads, both indexes and WAL in this lab"
    )
    options = parser.parse_args()
    if options.orm:
        for key in tuple(os.environ):
            if key.startswith(("PG", "DJANGO_")):
                del os.environ[key]
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    run_lab(options.bindir.resolve(strict=True), options.plans, options.orm)
