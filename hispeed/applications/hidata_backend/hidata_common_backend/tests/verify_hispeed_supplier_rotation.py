"""Real PostgreSQL rotation transactions, in a disposable Unix-socket cluster.

No live application database or provider credential is read or changed. Only the
supplier catalog transport is substituted; importer, versions and locks are real.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import os
import runpy
import subprocess
import tempfile
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]


def check(socket_path):
    import django
    from cryptography.fernet import Fernet
    from django.conf import settings

    settings.configure(INSTALLED_APPS=["django.contrib.contenttypes"], USE_TZ=True,
        DATABASES={"default": {"ENGINE": "django.db.backends.postgresql", "NAME": "postgres",
            "USER": "rotation_test", "HOST": socket_path, "PORT": "55442",
            "OPTIONS": {"options": "-c statement_timeout=15000 -c lock_timeout=10000"}}})
    django.setup()
    from django.db import connection, connections, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiProvider, AiModel
    from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication, OpenModelPublicationVersion
    from applications.hidata_backend.hidata_common_backend.src.service import open_supplier_rotation as rotation
    from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service as runtime
    from applications.hidata_backend.hidata_common_backend.src.service import open_publication_version_service as versions
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

    with connection.schema_editor() as editor:
        for model in (AiProvider, AiModel, OpenMediaConnection, OpenModelPublication, OpenModelPublicationVersion):
            editor.create_model(model)
    os.environ["HIDATA_OPEN_MEDIA_MASTER_KEY"] = Fernet.generate_key().decode()
    bundle = {"models": [{"id": name} for name in ("first-model", "second-model")], "logical": [],
        "cards": [{"name": name, "type": "image", "param_schema": {}} for name in ("first-model", "second-model")],
        "pricing": [{"name": name, "channel_groups": [{"user_price_rmb": "0.01"}]} for name in ("first-model", "second-model")], "complete": True}
    catalog_gate = None

    def catalog(action, payload):
        assert action == "catalog", "Paid supplier calls are forbidden"
        if catalog_gate:
            catalog_gate.wait(timeout=10)
        return deepcopy(bundle)

    def preview(secret, target="https://supplier.example.test"):
        return rotation.preview(source_connection_id=OpenModelPublication.objects.first().open_media_connection_id,
            base_url=target, api_key=secret)

    def apply(plan, secret):
        return rotation.apply(preview_token=plan["preview_token"], api_key=secret, confirmed=True)

    def race(actions):
        start = Barrier(2)
        def contender(action):
            try:
                start.wait(timeout=10)
                return action()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(contender, action) for action in actions]
            return [future.result(timeout=30) for future in futures]

    with patch.object(runtime.aiend_client, "open_media", side_effect=catalog):
        runtime.import_catalog(base_url="https://supplier.example.test", api_key="fixture-old-key")
        original_connections = list(OpenMediaConnection.objects.order_by("id").values())
        original_revisions = list(OpenModelPublicationVersion.objects.order_by("id").values())
        plan = preview("fixture-new-key")
        catalog_gate = Barrier(2)
        results = race([lambda: apply(plan, "fixture-new-key"), lambda: apply(plan, "fixture-new-key")])
        catalog_gate = None
        assert sorted(result["replayed"] for result in results) == [False, True]
        assert OpenMediaConnection.objects.count() == OpenModelPublicationVersion.objects.count() == 4
        assert all(row.active_version == 2 for row in OpenModelPublication.objects.all())
        assert list(OpenMediaConnection.objects.filter(pk__in=[row["id"] for row in original_connections]).order_by("id").values()) == original_connections
        assert list(OpenModelPublicationVersion.objects.filter(pk__in=[row["id"] for row in original_revisions]).order_by("id").values()) == original_revisions
        print("PASS: concurrent confirmation of one plan creates one complete revision; replay creates no duplicates")
        print("PASS: original encrypted connections, prices and immutable version history remain unchanged")

        first = preview("fixture-next-a", "https://next-a.example.test")
        second = preview("fixture-next-b", "https://next-b.example.test")
        catalog_gate = Barrier(2)
        def outcome(plan, secret):
            try:
                apply(plan, secret)
                return "applied"
            except BusinessException as error:
                assert error.status_code == 409
                return "conflict"
        results = race([lambda: outcome(first, "fixture-next-a"), lambda: outcome(second, "fixture-next-b")])
        catalog_gate = None
        assert sorted(results) == ["applied", "conflict"]
        assert OpenMediaConnection.objects.count() == OpenModelPublicationVersion.objects.count() == 6
        assert all(row.active_version == 3 for row in OpenModelPublication.objects.all())
        urls = set(OpenMediaConnection.objects.filter(pk__in=OpenModelPublication.objects.values("open_media_connection_id")).values_list("base_url", flat=True))
        assert len(urls) == 1
        print("PASS: competing plans cannot mix sources or overwrite the winning rotation")

        plan = preview("fixture-rollback-key")
        before = list(OpenModelPublication.objects.order_by("public_id").values())
        create = rotation.create_connection
        writes = []
        def fail_second(**kwargs):
            if writes:
                raise BusinessException("intentional second-write failure", 503)
            row = create(**kwargs)
            writes.append(row.pk)
            return row
        with patch.object(rotation, "create_connection", side_effect=fail_second):
            try:
                apply(plan, "fixture-rollback-key")
                raise AssertionError("injected failure did not run")
            except BusinessException as error:
                assert error.status_code == 503
        assert list(OpenModelPublication.objects.order_by("public_id").values()) == before
        assert OpenMediaConnection.objects.count() == OpenModelPublicationVersion.objects.count() == 6
        assert len(apply(plan, "fixture-rollback-key")["rotated"]) == 2
        assert OpenMediaConnection.objects.count() == OpenModelPublicationVersion.objects.count() == 8
        print("PASS: mid-batch failure rolls back all routes/connections/versions; the same plan can retry")

        for row in OpenModelPublication.objects.all():
            with transaction.atomic():
                row = OpenModelPublication.objects.select_for_update().get(pk=row.pk)
                revision = OpenModelPublicationVersion.objects.get(publication=row, version=1)
                versions.apply(row, revision)
        assert set(OpenModelPublication.objects.values_list("open_media_connection_id", flat=True)) == {row["id"] for row in original_connections}
        assert all(row.active_version == 1 for row in OpenModelPublication.objects.all())
        assert OpenModelPublicationVersion.objects.count() == 8
        print("PASS: existing version rollback restores original routes without deleting release history")
    connections.close_all()


if __name__ == "__main__":
    runpy.run_path(str(ROOT / "deploy/releases/20261203-open-platform-step1/run_offline_tests.py"))
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="hispeed-rotation-", dir="/tmp") as scratch:
        data = str(Path(scratch) / "data")
        ctl = [str(bindir / "pg_ctl"), "-D", data, "-w"]
        subprocess.run([str(bindir / "initdb"), "-D", data, "-U", "rotation_test", "-A", "trust", "--no-locale"], check=True, stdout=subprocess.DEVNULL)
        subprocess.run([*ctl, "-o", f"-h '' -k {scratch} -p 55442 -F", "-l", str(Path(scratch) / "postgres.log"), "start"], check=True, stdout=subprocess.DEVNULL)
        try:
            check(scratch)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True, stdout=subprocess.DEVNULL)
