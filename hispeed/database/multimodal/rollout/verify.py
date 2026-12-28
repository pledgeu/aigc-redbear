"""Private PG16/17 cluster only. No DSN, live settings or external model calls."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from .. import stages
from ..verify import DDL


def run(bindir, root):
    data = Path(root) / "data"
    env = dict(
        PATH=f"{bindir}:/usr/bin:/bin", HOME=root, LC_ALL="C", PGPASSFILE="/dev/null"
    )
    conn = ["-h", root, "-p", stages.PORT, "-U", stages.OWNER]

    def cmd(tool, *args):
        result = subprocess.run(
            [bindir / tool, *args], env=env, text=True, capture_output=True
        )
        if result.returncode:
            raise RuntimeError(result.stderr)
        return result.stdout.strip()

    def script(name):
        cmd(
            "psql",
            "-XqAt",
            *conn,
            "-d",
            stages.DB,
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            f"target_db={stages.DB}",
            "-c",
            f"SET hs_mm.rollout_database='{stages.DB}'",
            "-f",
            stages.HERE / (name + ".sql"),
        )

    print(cmd("postgres", "--version"))
    cmd(
        "initdb",
        "-U",
        stages.OWNER,
        "--no-locale",
        "-E",
        "UTF8",
        "--auth-local=trust",
        "--auth-host=reject",
        "-D",
        data,
    )
    try:
        cmd(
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
        cmd("createdb", *conn, stages.DB)
        stages.configure(root)
        stages.create_schema(root, True)
        from django.db import connections
        from ..tests import world
        from . import checks

        for name in DDL[1:]:
            script(name)
        world.catalogue()
        world.tariffs()
        script("roles/install")
        script("rollout/install")
        checks.run()
        connections.close_all()
    finally:
        if (data / "postmaster.pid").exists():
            cmd("pg_ctl", "-D", data, "-w", "-m", "immediate", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--bindir", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="hsmm-route-", dir="/tmp") as root:
        run(parser.parse_args().bindir.resolve(), root)
