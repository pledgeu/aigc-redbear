"""Run this role matrix on a disposable private PG socket only. No caller DSN or network."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MM = HERE.parents[1]
sys.path.insert(0, str(MM.parents[1]))
from database.multimodal import stages  # noqa: E402

stages.DB = "hsmm_canary"
USERS = ("api", "admin", "worker", "webhook", "maintenance", "pilot", "observer")


def matrix():
    from django.db import connection, transaction, DatabaseError

    def query(sql):
        with connection.cursor() as cur:
            cur.execute(sql)
            return cur.fetchone() if cur.description else None

    def switch(role):
        connection.close()
        login = "hs_login_" + role
        connection.settings_dict["USER"] = login
        search = {
            "pilot": "pg_catalog,hs_mm_access,hidata_common,pg_temp",
            "observer": "pg_catalog,hs_mm_observe,hs_mm_access,hs_mm,hidata_common,pg_temp",
        }.get(role, "hidata_common,hidata_ai,public")
        connection.settings_dict["OPTIONS"]["options"] = f"-c search_path={search} -c statement_timeout=10000"
        assert query("""SELECT current_database(),session_user,current_user,rolsuper,inet_server_addr()
                        FROM pg_roles WHERE rolname=current_user""") == (
            "hsmm_canary",
            login,
            login,
            False,
            None,
        )

    def deny(sql):
        try:
            with transaction.atomic():
                query(sql)
                raise AssertionError(sql)
        except DatabaseError as e:
            assert e.__cause__.sqlstate in ("42501", "25006"), e

    for role in USERS:
        switch(role)
        deny("CREATE TABLE hidata_common.unauthorized(id int)")
        deny("UPDATE hidata_common.point_transactions SET change_amount=0 WHERE false")
        deny("SET ROLE hsmm_stage_owner")
        if role != "admin":
            deny("UPDATE hidata_common.system_configs SET config_value='{}' WHERE false")
        if role not in ("admin", "api", "worker"):
            deny("SELECT encrypted_key FROM hidata_common.open_media_connections LIMIT 1")
        if role not in ("observer", "pilot"):
            deny("SELECT * FROM hs_mm.requests")
    print("PASS 7 real sessions and privilege denials", flush=True)
    from database.multimodal.canary.access.paths import live_paths

    live_paths(switch)


def run(tmp, bindir):
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", HOME=str(tmp), LC_ALL="C", PGPASSFILE="/dev/null")
    data = tmp / "pg"
    db = stages.DB
    args = ["-h", tmp, "-U", stages.OWNER, "-p", stages.PORT]

    def cmd(tool, *items, expect=None):
        p = subprocess.run([bindir / tool, *items], text=True, capture_output=True, env=env)
        if expect is not None:
            if not p.returncode or expect not in p.stderr:
                raise RuntimeError(f"Expected {expect}: {p.stderr}")
        elif p.returncode:
            raise RuntimeError(f"{p.stdout}\n{p.stderr}")
        return p.stdout.strip()

    def sql(*items, target=db, expect=None):
        return cmd(
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            f"target_db={target}",
            *args,
            "-d",
            db,
            *items,
            expect=expect,
        )

    def file(name, **kwargs):
        return sql("-f", HERE / f"{name}.sql", **kwargs)

    print(cmd("postgres", "--version"))
    cmd(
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
        cmd(
            "pg_ctl",
            "-w",
            "-D",
            data,
            "-l",
            tmp / "postgres.log",
            "-o",
            f"-h '' -k {tmp} -p {stages.PORT} -c unix_socket_permissions=0700",
            "start",
        )
        cmd("createdb", *args, db)
        stages.configure(str(tmp))
        from django.db import connections

        stages.create_schema(str(tmp), False)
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
            sql("-f", MM / f"{source}.sql")
        file("install", target="mismatch", expect="Check target_db")
        sql("-c", "CREATE ROLE hs_login_api")
        file("install", expect="Unknown or elevated service role")
        sql("-c", "DROP ROLE hs_login_api")
        file("install")
        sql("-c", "REVOKE UPDATE(checksum) ON hidata_common.files FROM hs_login_api")
        file("verify", expect="Review service access")
        print(file("install"), flush=True)
        for name in USERS:
            sql("-c", f"ALTER ROLE hs_login_{name} LOGIN")
        file("verify")
        file("rollback", expect="Drain and disable")
        sql("-c", "GRANT UPDATE ON hidata_common.user_point_accounts TO hs_login_observer")
        file("verify", expect="Review service access")
        sql("-c", "REVOKE UPDATE ON hidata_common.user_point_accounts FROM hs_login_observer")
        file("verify")
        matrix()
        connections.close_all()
        for name in USERS:
            sql("-c", f"ALTER ROLE hs_login_{name} NOLOGIN")
        cmd("pg_dump", *args, "-d", db, "-Fc", "-f", tmp / "after.pg")
        file("rollback")
        file("install")
        file("rollback")
        sql("-f", MM / "roles/rollback.sql")
        cmd("dropdb", *args, db)
        cmd("createdb", *args, db)
        file("restore")
        cmd(
            "pg_restore",
            *args,
            "-d",
            db,
            "--no-owner",
            "--single-transaction",
            "--exit-on-error",
            tmp / "after.pg",
        )
        file("verify")
        file("rollback")
        sql("-f", MM / "roles/rollback.sql")
        print(
            "PASS marked roles, drift detection, disable guard, grants-only rollback and complete ACL restore"
        )
    finally:
        if "connections" in locals():
            connections.close_all()
        if (data / "postmaster.pid").exists():
            cmd("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="hs-mm-accounts-", dir="/tmp") as root:
        run(Path(root), parser.parse_args().bindir.resolve(strict=True))
