"""Only run against new temporary PostgreSQL clusters, never a caller-supplied database."""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

HERE = Path(__file__).resolve().parent
DDL = ("00_baseline", "05_preflight", "10_catalog", "20_metering", "21_facts",
       "22_admission", "finance/30_wallet", "31_settlement", "40_async")


def check_all(bindir):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="hsmm-all-") as root:
        data = Path(root) / 'pg'
        conn = ["-h", root, "-U", "lab_owner", "-p", "55492"]
        db = "hsmm_lab_full"
        env = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": root, "PGPASSFILE": "/dev/null", "LC_ALL": "C"}

        def run(tool, *cmd, refusal=None):
            p = subprocess.run([bindir / tool, *cmd], text=True, capture_output=True, env=env)
            if refusal is None and p.returncode:
                raise RuntimeError(f"{cmd}: {p.stderr} {p.stdout}")
            if refusal and (not p.returncode or refusal not in p.stderr):
                raise RuntimeError(f"Expected {refusal!r}, got {p.stderr!r}")
            return p.stdout.strip()

        def sql(*args, **options):
            return run("psql", "-XqAt", *conn, "-d", db, "-v", "ON_ERROR_STOP=1", *args, **options)

        def script(name, **options):
            sql("-f", HERE / f"{name}.sql", **options)

        print(run("postgres", "--version"), flush=True)
        run("initdb", "-U", "lab_owner", "--auth-local=trust", "--auth-host=reject", "--no-locale",
            "-E", "UTF8", "-D", data)
        try:
            run("pg_ctl", "-D", data, "-l", Path(root) / "pg.log", "-o",
                f"-k {root} -c listen_addresses='' -c unix_socket_permissions=0700 -p 55492", "-w", "start")
            run("createdb", *conn, db)
            script("10_catalog", refusal="hispeed_schema_version")
            script("00_baseline")
            script("00_baseline", refusal="empty disposable")
            sql("-c", "BEGIN; ALTER TABLE hidata_common.open_api_keys ADD COLUMN unexpected int;",
                "-f", HERE / "05_preflight.sql", refusal="Review column drift on open_api_keys")
            sql("-c", "BEGIN; DROP INDEX hidata_common.uq_payment_order_success;"
                "CREATE UNIQUE INDEX uq_payment_order_success ON hidata_common.payments(id);",
                "-f", HERE / "05_preflight.sql", refusal="Review missing core")
            for name in DDL[1:]:
                script(name)
            script("05_preflight", refusal="Expected unextended")
            script("10_catalog", refusal="already exists")
            tables = sql("-c", """SELECT c.relname,a.attname FROM pg_class c
                JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
                WHERE relnamespace IN ('hidata_common'::regnamespace,'hs_mm'::regnamespace)
                AND relkind IN ('r','p') AND NOT relispartition ORDER BY c.relname,a.attnum""")
            dictionary = (HERE / 'DICTIONARY.md').read_text()
            inventory = (HERE / 'TABLES.md').read_text()
            cols = tables.splitlines()
            for row in cols:
                table, column = row.split('|')
                assert f'DICTIONARY.md#{table})' in inventory
                section = dictionary.split(f'\n### {table}\n', 1)[1].split('\n### ', 1)[0]
                assert f'|`{column}`|' in section, row
            assert len(cols) == 631 and dictionary.count('\n### ') == 70
            assert sql("-c", """SELECT count(*) FROM pg_class WHERE relispartition AND relkind='r'
                AND relnamespace='hs_mm'::regnamespace""") == '24'
            print('PASS installation, drift/reinstall guards, 70 tables, 631 dictionary fields and 24 partitions')
            for name in ("fixture", "contracts", "pricing", "async", "archive"):
                script("tests/" + name)
                print("PASS", name)
            sql("-c", """SELECT state FROM hs_mm.apply_wallet('10000000-0000-0000-0000-000000000002','hold');
                INSERT INTO hs_mm.task_control(task_id,deadline_at) VALUES (2,now()+interval '30 minutes');""")
            start = Barrier(12, timeout=30)

            def claim(_):
                start.wait()
                return sql("-c", "SELECT work FROM hs_mm.claim_task(2,1)")

            with ThreadPoolExecutor(max_workers=12) as pool:
                work = list(pool.map(claim, range(12)))
            assert work.count('submit') == 1 and work.count('') == 11, work
            assert sql("-c", "SELECT count(*) FROM hs_mm.attempts WHERE request_id='10000000-0000-0000-0000-000000000002'") == "1"
            print('PASS 12 competing claimants, one durable submission intent', flush=True)
        finally:
            if (data / 'postmaster.pid').exists():
                run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", required=True, type=Path)
    parser.add_argument("--full", action="store_true", help="Include wallet races and index benchmarks")
    args = parser.parse_args()
    binary = args.bindir.resolve(strict=True)
    check_all(binary)
    if args.full:
        for script, option in [("finance/verify_wallet.py", "--bin"), ("optimization/benchmark.py", "--bindir")]:
            subprocess.run([sys.executable, HERE / script, option, binary], check=True,
                           env={k: v for k, v in os.environ.items() if not k.startswith('PG')})
