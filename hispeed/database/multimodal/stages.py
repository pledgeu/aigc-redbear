"""Exercise the real Django models, both indexes and the selected phases in a new cluster.

No DSN, .env or existing database is accepted. Run from hispeed/ with its own venv.
"""

import argparse
import importlib
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PHASES = ("indexes", "p0", "p1", "p2")
DB = "hsmm_lab_django"
OWNER = "hsmm_stage_owner"
PORT = "55491"


def configure(socket_dir):
    import django
    from django.conf import settings
    from dotenv import dotenv_values

    os.environ.clear()
    os.environ.update(PATH="/usr/bin:/bin", HOME=socket_dir, PYTHON_DOTENV_DISABLED="1")
    for example in ("backend.env.example", "offline.env"):
        for name, value in dotenv_values(ROOT / "env" / example, interpolate=False).items():
            if value is not None and not name.startswith(("PG", "DEV_", "TEST_", "PROD_", "STAGING_")):
                os.environ[name] = value
    os.environ.update(
        PYTHON_DOTENV_DISABLED="1",
        APP_ENV="development",
        ADMIN_ALLOWED_ACCOUNTS="lab-admin",
        GENERATION_QUOTE_SECRET="offline-hsmm-quote-key-test-32-characters-only",
        JWT_SECRET="isolated-test-only-not-a-real-secret-1234",
        JWT_ISSUER="hidata-common",
        JWT_AUDIENCE="hidata_common_backend",
        JWT_AUDIENCES="hidata_common_backend,hidata_manage_backend",
        DATABASE_NAME=DB,
        DATABASE_HOST=socket_dir,
        DATABASE_USER=OWNER,
        DATABASE_PORT=PORT,
        DATABASE_PASSWORD="",
        REDIS_HOST="127.0.0.1",
        REDIS_PORT="1",
        CELERY_BROKER_URL="redis://127.0.0.1:1/0",
        ALIBAILIAN_API_KEY="synthetic",
        HUOSHANFANGZHOU_API_KEY="synthetic",
        ALIYUN_OSS_BUCKET="offline",
        ALIYUN_OSS_REGION="cn-guangzhou",
        ALIYUN_OSS_ACCESS_KEY_ID="synthetic",
        ALIYUN_OSS_ACCESS_KEY_SECRET="synthetic",
    )
    settings.configure(
        INSTALLED_APPS=["django.contrib.contenttypes"],
        USE_TZ=True,
        TIME_ZONE="UTC",
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": DB,
                "USER": OWNER,
                "HOST": socket_dir,
                "PORT": PORT,
                "OPTIONS": {
                    "options": "-c search_path=hidata_common,hidata_ai,public -c statement_timeout=30000"
                },
            }
        },
    )
    django.setup()


def create_schema(socket_dir, orm_indexes):
    from django.apps import apps
    from django.db import connection, transaction

    from database.multimodal.optimization.django_indexes import index_definitions

    package = "applications.hidata_backend.hidata_common_backend.src.model"
    for path in sorted((ROOT / package.replace(".", "/")).glob("*.py")):
        importlib.import_module(f"{package}.{path.stem}")
    models = list(apps.all_models["hidata"].values())
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("""SELECT current_database(),current_user,current_setting('unix_socket_directories'),
                         current_setting('listen_addresses'),inet_server_addr(),to_regnamespace('hidata_common')""")
        if cur.fetchone() != (DB, OWNER, socket_dir, "", None, None):
            raise RuntimeError("Not a new private database")
        cur.execute("CREATE SCHEMA hidata_common")
        cur.execute("CREATE SCHEMA hidata_ai")
        with connection.schema_editor() as editor:
            for model in models:
                editor.create_model(model)
            if orm_indexes:
                for model, index in index_definitions():
                    editor.add_index(model, index)
        cur.execute("CREATE TABLE public.hispeed_schema_version(version integer PRIMARY KEY)")
        cur.execute("INSERT INTO public.hispeed_schema_version VALUES (1)")
    print(f"Created {len(models)} Django models in an isolated, empty database", flush=True)


def exercise(bindir, root, through, orm_indexes, only):
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", LC_ALL="C", HOME=root, PGPASSFILE="/dev/null")
    data = Path(root) / "pg"

    def run(tool, *args):
        result = subprocess.run([bindir / tool, *args], env=env, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"{tool}: {result.stderr} {result.stdout}")
        return result.stdout.strip()

    def psql(name, *args):
        return run(
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-h",
            root,
            "-p",
            PORT,
            "-U",
            OWNER,
            "-d",
            DB,
            *args,
            "-f",
            HERE / (name + ".sql"),
        )

    print(run("postgres", "--version"))
    run(
        "initdb",
        "-D",
        data,
        "-U",
        OWNER,
        "--no-locale",
        "-E",
        "UTF8",
        "--auth-local=trust",
        "--auth-host=reject",
    )
    try:
        run(
            "pg_ctl",
            "-w",
            "-D",
            data,
            "-l",
            Path(root) / "server.log",
            "-o",
            f"-h '' -k {root} -p {PORT} -c unix_socket_permissions=0700",
            "start",
        )
        run("createdb", "-h", root, "-p", PORT, "-U", OWNER, DB)
        configure(root)
        from django.db import connection, connections, transaction

        create_schema(root, orm_indexes)
        batch = uuid.uuid4()
        for target in ("history", "webhook"):
            # Concurrent builds use a new session. For ORM-created indexes this checks exact parity.
            output = psql(
                "optimization/apply",
                "-v",
                f"hsmm_database={DB}",
                "-v",
                f"hsmm_run={batch}",
                "-v",
                f"hsmm_target={target}",
            )
            assert ("Equivalent index present" in output) == orm_indexes, output
        with connection.cursor() as cur:
            cur.execute("""SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
                 WHERE i.indisvalid AND i.indisready AND c.relnamespace='hidata_common'::regnamespace
                   AND c.relname IN ('ix_hsmm_generation_model_history','ix_hsmm_hook_awaiting')""")
            assert cur.fetchone() == (2,)
        print("PASS indexes", "schema_editor parity" if orm_indexes else "concurrent installation")
        if through == "indexes":
            return

        from database.multimodal.tests import world

        print(psql("05_preflight"))
        psql("10_catalog")
        world.catalogue()
        for phase, files, test_module, count in (
            ("p0", (), "catalog_orm", 17),
            (
                "p1",
                ("20_metering", "21_facts", "22_admission", "finance/30_wallet", "31_settlement"),
                "billing_orm",
                32,
            ),
            ("p2", ("40_async",), "worker_orm", 37),
        ):
            for name in files:
                psql(name)
            if phase == "p1":
                world.tariffs()
            with connection.cursor() as cur:
                cur.execute("""SELECT count(*) FROM pg_class WHERE relnamespace='hs_mm'::regnamespace
                               AND relkind IN ('r','p') AND NOT relispartition""")
                assert cur.fetchone() == (count,)
            if not only or through == phase:
                module = importlib.import_module(f"database.multimodal.tests.{test_module}")
                if phase == "p2":
                    module.run()
                else:
                    with transaction.atomic(), connection.cursor() as cur:
                        module.run()
                        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
                        transaction.set_rollback(True)
                if phase == "p1":
                    from database.multimodal.tests import contention

                    contention.run()
                print(f"PASS {phase.upper()} Django + {count} extension tables", flush=True)
            if through == phase:
                break
    finally:
        if "connections" in locals():
            connections.close_all()
        if (data / "postmaster.pid").exists():
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", required=True, type=Path)
    parser.add_argument("--through", choices=PHASES, default="p2")
    parser.add_argument("--only", action="store_true", help="Run only the selected stage's assertions")
    parser.add_argument(
        "--orm-indexes", action="store_true", help="Declare the indexes during initial schema creation"
    )
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="hsmm-django-", dir="/tmp") as tmp:
        exercise(args.bindir.resolve(strict=True), tmp, args.through, args.orm_indexes, args.only)
