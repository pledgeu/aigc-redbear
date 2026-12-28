"""Exercise role installation and real non-superuser connections in an empty private PG cluster."""

import argparse
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from database.multimodal.stages import DB, OWNER, PORT, configure, create_schema  # noqa: E402 - standalone path above

GROUPS = ("hs_mm_observer", "hs_mm_pilot", "hs_legacy_runtime")


def legacy_success():
    """Run legacy claim, output replacement, asset creation and settlement, then roll back the fixture."""
    from django.db import connection, transaction
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import FileMapper
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
        GenerationMapper,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
        GenerateTask,
        GenerateTaskOutput,
        UserAsset,
    )
    from applications.hidata_backend.hidata_common_backend.src.service import generation_points
    from applications.hidata_backend.hidata_common_backend.src.service.assets_service import AssetService

    with transaction.atomic(), connection.cursor() as cur:
        task = GenerateTask.objects.create(
            task_id="GT-legacy", user_id=1, task_type="text_to_image", model_id=1, quoted_point=11
        )
        generation_points.freeze_points(task)
        started = timezone.now()
        assert GenerationMapper.claim_task_for_execution(task.pk, started, claim_started_at=started) == 1
        assert GenerationMapper.lock_execution_claim(task.pk, started)
        image = File.objects.create(
            user_id=1, file_type="image", file_name="fixture.png", storage_path="temp/fixture.png", status=0
        )
        GenerateTaskOutput.objects.create(task=task, user_id=1, output_type="image", file=image)
        assert GenerationMapper.delete_task_outputs(task.pk, 2) == 0
        assert GenerationMapper.delete_task_outputs(task.pk, 1) == 1
        assert GenerationMapper.delete_task_outputs(task.pk, 1) == 0
        assert File.objects.filter(pk=image.pk, status=0).exists()
        output = GenerationMapper.create_task_output(
            GenerateTaskOutput(task=task, user_id=1, output_type="image", file=image)
        )
        assert FileMapper.mark_file_uploaded(1, image.pk) == 1
        (asset,) = AssetService.create_task_assets(task)
        assert asset.output_id == output.pk and asset.file_id == image.pk
        assert generation_points.settle_points(task, 8) == 8
        assert GenerationMapper.mark_task_success(task.pk, {}, 8, {}, started) == 1
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cur.execute("SELECT balance,frozen_balance FROM user_point_accounts WHERE user_id=1")
        assert cur.fetchone() == (992, 0)
        transaction.set_rollback(True)
    assert not UserAsset.objects.filter(pk=asset.pk).exists()
    assert not GenerateTaskOutput.objects.filter(task_id=task.pk).exists()
    assert not File.objects.filter(pk=image.pk).exists()


def check_orm():
    from django.db import connection, transaction, DatabaseError
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.service.open_inference_access import (
        credential,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import Caller
    from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import (
        OpenWebhookConfig,
    )
    from database.multimodal.gateway import billing, catalog, worker, media
    from database.multimodal.tests import world

    def scalar(query):
        with connection.cursor() as cur:
            cur.execute(query)
            return cur.fetchone()[0]

    def deny(query):
        try:
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute(query)
                raise AssertionError(query)
        except DatabaseError as exc:
            assert exc.__cause__.sqlstate == "42501", exc

    def connect(group, path):
        connection.close()
        login = f"demo_{group}"
        connection.settings_dict["USER"] = login
        connection.settings_dict["OPTIONS"][
            "options"
        ] = f"-c search_path=pg_catalog,{path},hidata_common,pg_temp"
        assert scalar("SELECT session_user") == login
        assert not scalar("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")
        deny("CREATE TABLE hidata_common.unauthorized(id int)")
        deny("TRUNCATE hidata_common.point_transactions")
        deny("UPDATE hidata_common.point_transactions SET change_amount=1000")
        deny("DELETE FROM hidata_common.generate_tasks")
        deny("DELETE FROM hidata_common.user_assets")
        deny("DELETE FROM hidata_common.files")
        if group != "hs_legacy_runtime":
            deny("DELETE FROM hidata_common.generate_task_outputs")
            deny("INSERT INTO hidata_common.user_assets DEFAULT VALUES")
        deny("SET ROLE hsmm_stage_owner")
        deny(f"SET ROLE {group}")

    connect("hs_legacy_runtime", "hidata_ai")
    caller, _ = credential("0" * 64, Caller)
    assert caller.key_id == world.KEY
    OpenWebhookConfig.objects.create(
        application_id=world.APP,
        version=1,
        enabled=True,
        url="https://example.invalid",
        encrypted_key="dummy",
    )
    deny("SELECT * FROM hs_mm.requests")
    deny("UPDATE hidata_common.ai_providers SET config='{}'")
    deny("UPDATE hidata_common.user_assets SET status=2")
    legacy_success()
    print("PASS legacy auth, scoped output replacement, asset, settlement and disabled admin paths")

    connect("hs_mm_pilot", "hs_mm_access")
    deny("SELECT digest FROM hidata_common.open_api_keys")
    deny("UPDATE hs_mm.rates SET unit_price=0")
    deny("UPDATE hs_mm.routes SET enabled=false")
    deny("DELETE FROM hs_mm.reservation_events")
    deny("SELECT hs_mm.prepare_month(current_date)")
    assert scalar("SELECT encrypted_key FROM open_webhook_configs LIMIT 1") is None

    def enqueue(pk):
        return worker.enqueue(pk, deadline_at=timezone.now() + timedelta(hours=1))

    cancelled = world.submit("cancel", enqueue=enqueue)
    assert worker.cancel_pending(caller, cancelled.task_number)
    assert not worker.cancel_pending(caller, cancelled.task_number)
    order = world.submit("deliver", enqueue=enqueue)
    assert order.created and not world.submit("deliver", enqueue=enqueue).created
    claim = worker.claim(order.task_id)
    assert claim.work == "submit"
    worker.record_outcome(claim, state="rejected", error="busy")
    switch = worker.claim(order.task_id)
    assert claim.channel_id != switch.channel_id
    worker.record_outcome(switch, state="unknown", error="network_timeout")
    resume = worker.claim(order.task_id)
    assert resume.work == "reconcile" and resume.submit_key == switch.submit_key
    notice = worker.Notice(resume.channel_id, "upstream", "done")
    assert worker.receive_callback(notice, event_type="succeeded", verified_body=b"sample")
    worker.record_outcome(resume, state="succeeded", upstream_id="upstream", notice=notice)
    store = worker.claim(order.task_id)
    image = worker.prepare_output(store, role="result", mime="image/png", size=128)
    assert worker.deliver(store, outputs=[image], settle=world.settle) == 7
    user = dict(user_id=1, application_id=world.APP, key_id=world.KEY, model="x")
    assert media.authorized_file(image.file_id, **user).storage_path == image.object_key
    assert scalar("SELECT balance=993 AND frozen_balance=0 FROM user_point_accounts WHERE user_id=1")
    assert scalar("SELECT count(*) FROM open_webhook_deliveries WHERE status='awaiting'") == 2
    print(
        "PASS trusted pilot hold, replay, cancel, reroute, reconcile, callback, capture and file ownership"
    )

    connect("hs_mm_observer", "hs_mm_observe,hs_mm_access,hs_mm")
    for statement in (
        "UPDATE hidata_common.user_point_accounts SET balance=1",
        "SELECT hs_mm.apply_wallet(NULL,'hold')",
        "SELECT account FROM hidata_common.users",
        "SELECT password_hash FROM hidata_common.users",
        "SELECT encrypted_key FROM hidata_common.open_media_connections",
        "SELECT config FROM hidata_common.ai_providers",
        "SELECT ciphertext FROM hs_mm.channels",
        "SELECT snapshot FROM hidata_common.open_generations",
        "SELECT result_summary FROM hidata_common.generate_tasks",
        "SELECT prompt FROM hidata_common.generate_tasks",
        "SELECT digest FROM hidata_common.open_api_keys",
        "SELECT config_value FROM hidata_common.system_configs",
        "SET ROLE hs_mm_pilot",
    ):
        deny(statement)
    assert scalar("SELECT count(account) FROM users") == 0
    assert scalar("SELECT digest FROM open_api_keys LIMIT 1") is None
    assert scalar("SELECT count(*) FROM generate_tasks WHERE status='success'") == 1
    assert scalar("SELECT bool_and(snapshot ? 'release') FROM open_generations")
    assert catalog.shadow(**user, operation="generate")["provider_match"]
    result = billing.compare(
        order.request_id,
        (
            billing.Item("in", "prompt", "text"),
            billing.Item("out", "result", "image", width_px=1024, height_px=1024, quality="hd"),
        ),
    )
    assert result.proposed == result.previous == 7
    print("PASS observer catalog and charge comparison plus negative access checks")
    connection.close()


def run_cluster(bindir, tmp):
    data = tmp / "pg"
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", LC_ALL="C", HOME=str(tmp), PGPASSFILE="/dev/null")
    args = ["-h", str(tmp), "-p", PORT, "-U", OWNER]

    def run(tool, *command, expect=None):
        result = subprocess.run([bindir / tool, *command], capture_output=True, text=True, env=env)
        if expect is not None:
            if not result.returncode or expect not in result.stderr:
                raise AssertionError(result.stderr)
        elif result.returncode:
            raise RuntimeError(f"{tool}: {result.stderr} {result.stdout}")
        return result.stdout.strip()

    def sql(*command, db=DB, target=None, expect=None):
        return run(
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            f"target_db={target or db}",
            *args,
            "-d",
            db,
            *command,
            expect=expect,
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
            tmp / "postgres.log",
            "-o",
            f"-h '' -k {tmp} -p {PORT} -c unix_socket_permissions=0700",
            "start",
        )
        run("createdb", *args, DB)
        configure(str(tmp))
        from django.db import connections

        create_schema(str(tmp), False)
        from database.multimodal.tests import world

        for source in (
            "05_preflight",
            "10_catalog",
            "20_metering",
            "21_facts",
            "22_admission",
            "finance/30_wallet",
            "31_settlement",
            "40_async",
        ):
            sql("-f", HERE.parent / (source + ".sql"))
        world.catalogue()
        world.tariffs()
        sql("-f", HERE / "install.sql", target="mismatch", expect="Check target_db")
        print(sql("-f", HERE / "install.sql"))
        sql("-f", HERE / "install.sql", expect="already exists")
        sql("-f", HERE / "verify.sql")
        sql("-c", "GRANT SELECT (account) ON hidata_common.users TO hs_mm_observer")
        sql("-f", HERE / "verify.sql", expect="Unexpected observer")
        sql("-c", "REVOKE SELECT (account) ON hidata_common.users FROM hs_mm_observer")
        sql("-f", HERE / "verify.sql")
        for group in GROUPS:
            sql(
                "-c",
                f"CREATE ROLE demo_{group} LOGIN INHERIT; "
                f"GRANT {group} TO demo_{group} WITH INHERIT TRUE, SET FALSE, ADMIN FALSE",
            )
        sql("-f", HERE / "rollback.sql", expect="Drain consumers")
        check_orm()
        for group in GROUPS:
            sql("-c", f"DROP ROLE demo_{group}")
        run("pg_dump", *args, "-d", DB, "-Fc", "-f", tmp / "after.pg")
        sql("-f", HERE / "rollback.sql")
        assert sql("-c", "SELECT count(*) FROM hs_mm.requests") == "2"
        assert (
            sql(
                "-c",
                "SELECT count(*) FROM pg_roles "
                "WHERE rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime')",
            )
            == "0"
        )
        restored = "hsmm_role_restore"
        run("createdb", *args, restored)
        sql("-f", HERE / "restore_groups.sql", db=restored)
        run(
            "pg_restore",
            *args,
            "-d",
            restored,
            "--no-owner",
            "--exit-on-error",
            "--single-transaction",
            tmp / "after.pg",
        )
        sql("-f", HERE / "verify.sql", db=restored)
        sql("-f", HERE / "rollback.sql", db=restored)
        print("PASS guarded install, rollback preserving facts and ACL-bearing restore")
    finally:
        if "connections" in locals():
            connections.close_all()
        if (data / "postmaster.pid").exists():
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="hsmm-roles-", dir="/tmp") as root:
        run_cluster(parser.parse_args().bindir.resolve(strict=True), Path(root))
