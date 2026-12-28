"""Run with repository Python and local PostgreSQL tools. Uses only a private Unix socket."""
from pathlib import Path
import os
import runpy
import sys
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[4]


def check(socket_path):
    from django.conf import settings
    import django

    settings.configure(INSTALLED_APPS=["django.contrib.contenttypes"], USE_TZ=True, DATABASES={"default": {
        "ENGINE": "django.db.backends.postgresql", "NAME": "postgres", "USER": "hook_test", "HOST": socket_path,
        "PORT": "55439", "OPTIONS": {"options": "-c search_path=hidata_common,public"},
    }})
    django.setup()
    from django.db import connection, connections
    from applications.hidata_backend.hidata_common_backend.src.service import open_webhook_service as hooks

    with connection.cursor() as cursor:
        cursor.execute("CREATE SCHEMA hidata_common")
        cursor.execute("CREATE TABLE users (id bigint PRIMARY KEY, status smallint NOT NULL)")
        cursor.execute("CREATE TABLE open_applications (id uuid PRIMARY KEY, owner_id bigint REFERENCES users)")
        cursor.execute("CREATE TABLE generate_tasks (id bigint PRIMARY KEY, user_id bigint REFERENCES users)")
        cursor.execute("CREATE TABLE open_generations (id uuid PRIMARY KEY, application_id uuid REFERENCES open_applications,"
                       " task_id bigint REFERENCES generate_tasks)")
        cursor.execute((ROOT / "database/upgrades/20261203_open_platform_webhooks.sql").read_text())
        app = uuid4()
        cursor.execute("INSERT INTO users VALUES (1, 1)")
        cursor.execute("INSERT INTO open_applications VALUES (%s, 1)", [app])
        cursor.execute("INSERT INTO open_webhook_configs(application_id,version,url,enabled,encrypted_key) "
                       "VALUES (%s,1,'https://fixture.example.test',true,'fixture') RETURNING id", [app])
        cfg = cursor.fetchone()[0]
        for task in range(1, 25):
            generation = uuid4()
            cursor.execute("INSERT INTO generate_tasks VALUES (%s, 1)", [task])
            cursor.execute("INSERT INTO open_generations VALUES (%s, %s, %s)", [generation, app, task])
            cursor.execute("INSERT INTO open_webhook_deliveries(id,generation_id,config_id,status,next_attempt_at) "
                           "VALUES (%s,%s,%s,'pending',NOW())", [uuid4(), generation, cfg])

    def race(fn):
        gate = Barrier(8)

        def contender():
            try:
                gate.wait(timeout=10)
                return fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(contender) for _ in range(8)]
            return [future.result(timeout=15) for future in futures]

    batches = race(lambda: hooks._reserve_batch(100))
    reserved = [message for batch in batches for message in batch]
    assert len(reserved) == len({event for event, _ in reserved}) == hooks.DISPATCH_WINDOW == 16
    assert hooks._reserve_batch(100) == []
    event_id, token = reserved[0]
    claimed = race(lambda: hooks._claim(event_id, token))
    assert len([event for event in claimed if event]) == 1
    assert hooks.OpenWebhookDelivery.objects.get(pk=event_id).attempts == 1
    assert hooks._reserve_batch(100) == []
    hooks.OpenWebhookDelivery.objects.filter(pk=event_id).update(status="delivered", lease_token=None, lease_until=None)
    assert len(hooks._reserve_batch(100)) == 1
    connections.close_all()
    print("PASS: 8 concurrent sweepers reserved exactly 16 of 24 events; 8 workers claimed one event once; releasing one slot admitted one event.")


if __name__ == "__main__":
    offline = runpy.run_path(str(ROOT / "scripts/test.py"))["env"]
    sys.path.insert(0, str(ROOT))
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="hidata-hook-", dir="/tmp") as scratch:
        data = str(Path(scratch) / "data")
        ctl = [str(bindir / "pg_ctl"), "-D", data, "-w"]
        subprocess.run([str(bindir / "initdb"), "-D", data, "-U", "hook_test", "-A", "trust", "--no-locale"],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run([*ctl, "-o", f"-h '' -k {scratch} -p 55439 -F",
                        "-l", str(Path(scratch) / "postgres.log"), "start"], check=True, stdout=subprocess.DEVNULL)
        try:
            with patch.dict(os.environ, offline, clear=True), patch("dotenv.load_dotenv", return_value=False):
                check(scratch)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True, stdout=subprocess.DEVNULL)
