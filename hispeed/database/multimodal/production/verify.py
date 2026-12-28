"""Exercise this read model against a private Unix-only, disposable Django database."""

import argparse
from pathlib import Path
import subprocess
import tempfile

from .. import stages
from ..verify import DDL


def run(bindir, root):
    env = dict(
        PATH=f"{bindir}:/usr/bin:/bin", HOME=root, LC_ALL="C", PGPASSFILE="/dev/null"
    )
    data = Path(root) / "pg"
    db = stages.DB
    conn = ["-h", root, "-p", stages.PORT, "-U", stages.OWNER]

    def command(tool, *items, expect=None):
        p = subprocess.run(
            [bindir / tool, *items], env=env, text=True, capture_output=True
        )
        if expect:
            if not p.returncode or expect not in p.stderr:
                raise RuntimeError(p.stderr + p.stdout)
        elif p.returncode:
            raise RuntimeError(p.stderr + p.stdout)
        return p.stdout.strip()

    def sql(*args, user=stages.OWNER, target=None, expect=None):
        return command(
            "psql",
            "-XqAt",
            *conn,
            "-U",
            user,
            "-d",
            db,
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            f"target_db={target or db}",
            *args,
            expect=expect,
        )

    def script(name, **kwargs):
        return sql("-f", stages.HERE / (name + ".sql"), **kwargs)

    def snapshot():
        return sql(
            "-c",
            """SELECT count(*),sum(quoted_point),sum(cost_point) FROM hidata_common.generate_tasks;
        SELECT count(*),sum(change_amount) FROM hidata_common.point_transactions;
        SELECT count(*),sum(balance),sum(frozen_balance) FROM hidata_common.user_point_accounts;
        SELECT count(*) FROM hs_mm.requests; SELECT count(*) FROM hs_mm.reservations;
        SELECT count(*) FROM hs_mm.reservation_events""",
        )

    print(command("postgres", "--version"))
    command(
        "initdb",
        "-D",
        data,
        "-U",
        stages.OWNER,
        "--no-locale",
        "-E",
        "UTF8",
        "--auth-local=trust",
        "--auth-host=reject",
    )
    try:
        command(
            "pg_ctl",
            "-w",
            "-D",
            data,
            "-l",
            Path(root) / "pg.log",
            "-o",
            f"-h '' -k {root} -c unix_socket_permissions=0700 -p {stages.PORT}",
            "start",
        )
        command("createdb", *conn, db)
        stages.configure(root)
        stages.create_schema(root, True)
        from django.db import connections
        from ..tests import world
        from ..gateway import billing

        for source in DDL[1:]:
            script(source)
        world.catalogue()
        world.tariffs()
        order = world.submit("rehearsal")
        assert billing.release(order.request_id, "pre_dispatch_test") == "released"
        connections.close_all()
        command(
            "psql",
            "-XqAt",
            *conn,
            "-d",
            "postgres",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            f"ALTER DATABASE {db} RENAME TO hsmm_canary",
        )
        db = "hsmm_canary"
        script("canary/access/install")
        sql(
            "-c", "ALTER ROLE hs_login_observer LOGIN; ALTER ROLE hs_login_worker LOGIN"
        )
        script("production/fixture")
        baseline = snapshot()
        script("production/install", target="mismatch", expect="Check target_db")
        script("production/install")
        script("production/install", expect="already exists")
        script("canary/access/verify")
        print(script("production/verify"))
        script("production/assertions", user="hs_login_observer")
        script("production/normalized")
        sql(
            "-c",
            "SELECT * FROM hs_mm_observe.media_items",
            user="hs_login_worker",
            expect="permission denied",
        )
        sql(
            "-c",
            "SELECT prompt FROM hidata_common.generate_tasks",
            user="hs_login_observer",
            expect="permission denied",
        )
        exposed = sql(
            "-c",
            "SELECT * FROM hs_mm_observe.media_requests; SELECT * FROM hs_mm_observe.media_funds; "
            "SELECT * FROM hs_mm_observe.media_items; SELECT * FROM hs_mm_observe.media_channels; "
            "SELECT * FROM hs_mm_observe.seedance_specs",
            user="hs_login_observer",
        )
        assert "private-marker" not in exposed
        script("production/rollback")
        assert (
            sql("-c", "SELECT to_regclass('hs_mm_observe.media_requests') IS NULL")
            == "t"
        )
        script("production/install")
        script("production/verify")
        assert snapshot() == baseline
        print(
            "PASS application roles, split routes, ledger, independent usage, privacy and rollback/reinstall"
        )
    finally:
        if (data / "postmaster.pid").exists():
            command("pg_ctl", "-D", data, "-w", "-m", "immediate", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--bindir", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="hsmm-media-", dir="/tmp") as root:
        run(parser.parse_args().bindir.resolve(), root)
