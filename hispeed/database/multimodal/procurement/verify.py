"""Run from hispeed/ with python -m database.multimodal.procurement.verify --bindir ..."""

import argparse
import json
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

from ..verify import DDL
from .settlement import receipt_args

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parents[2] / "deploy/releases/20261216-mm-db"


def check_helper():
    sample = dict(reference="proof.sha256", source="settled", amount_cny=Decimal("0.010174"))
    result = receipt_args(**sample)
    assert result["counters"] == {"supplier.units": 10174}
    assert result["receipt"].amount == sample["amount_cny"]
    assert result == receipt_args(**{**sample, "amount_cny": Decimal("0.01017400")})
    assert receipt_args(**{**sample, "amount_cny": Decimal("9223372036854.775807")})["counters"] == {
        "supplier.units": 2**63 - 1
    }
    invalid = [
        {"source": "estimated"}, {"source": "manual"}, {"reference": " "}, {"reference": "x" * 226},
        {"amount_cny": 1.0}, {"amount_cny": Decimal("0")}, {"amount_cny": Decimal("-1")},
        {"amount_cny": Decimal("NaN")}, {"amount_cny": Decimal("Infinity")},
        {"amount_cny": Decimal(".0101749")}, {"amount_cny": Decimal("9223372036854.775808")},
    ]
    for patch in invalid:
        try:
            receipt_args(**{**sample, **patch})
        except ValueError:
            continue
        raise AssertionError(patch)
    print("PASS exact CNY, stable replay, invalid source, identity, sub-micro and overflow guards")


def check_pg(bindir, root, with_roles):
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", LC_ALL="C", HOME=root, PGPASSFILE="/dev/null")
    data = Path(root) / "pg"
    db = "hsmm_lab_receipts"
    conn = ["-h", root, "-p", "55494", "-U", "lab_owner"]

    def run(tool, *args, refusal=None):
        result = subprocess.run([bindir / tool, *args], env=env, capture_output=True, text=True)
        if refusal is not None:
            if not result.returncode or refusal not in result.stderr:
                raise RuntimeError(f"Expected {refusal!r}, got {result.stdout} {result.stderr}")
        elif result.returncode:
            raise RuntimeError(f"{args}: {result.stdout} {result.stderr}")
        return result.stdout.strip()

    def sql(*args, database=None, **options):
        return run("psql", *conn, "-XqAt", "-d", database or db, "-v", "ON_ERROR_STOP=1",
                   "-v", "pilot_gt=GT-audio", "-v", f"target_db={db}", *args, **options)

    print(run("postgres", "--version"))
    run("initdb", "-D", data, "-U", "lab_owner", "--no-locale", "-E", "UTF8",
        "--auth-local=trust", "--auth-host=reject")
    try:
        run("pg_ctl", "-w", "-D", data, "-l", Path(root) / "pg.log", "-o",
            f"-k {root} -c listen_addresses='' -c unix_socket_permissions=0700 -p 55494", "start")
        run("createdb", *conn, db)
        for name in DDL:
            sql("-f", HERE.parent / (name + ".sql"))
        sql("-f", HERE / "fixture.sql")
        sql("-c", f"ALTER DATABASE {db} RENAME TO hispeed_clone", database="postgres")
        db = "hispeed_clone"
        sql("-f", RELEASE / "shadow.sql", "-f", RELEASE / "video_shadow.sql")
        sql("-f", HERE / "enable_pilot.sql", refusal="Requires disposable")
        sql("-c", f"ALTER DATABASE {db} RENAME TO hsmm_pilot", database="postgres")
        db = "hsmm_pilot"
        report = json.loads(sql("-f", HERE / "reconcile.sql"))
        assert {row["family"]: row["receipt_units"] for row in report} == {
            "image": 117432, "audio": 10174, "video": None
        }
        if with_roles:
            sql("-f", HERE.parent / "roles/install.sql")
            restricted = sql("-c", "SET ROLE hs_mm_observer", "-f", HERE / "reconcile.sql")
            assert json.loads(restricted) == report
            print("PASS restricted observer sees identical verification results")
        for change in (
            "UPDATE provider_balance_calls SET cost_cny=0 WHERE task_id='GT-image'",
            "UPDATE provider_balance_calls SET manual_override=true WHERE task_id='GT-audio'",
            "UPDATE provider_balance_calls SET cost_source='settled' WHERE task_id='GT-video'",
            "UPDATE provider_balance_calls SET provider_code='dreamkey' WHERE task_id='GT-video'",
            "UPDATE provider_balance_calls SET provider_request_id='wrong' WHERE task_id='GT-image'",
            "UPDATE open_model_publications SET active_version=7 WHERE id=1",
            "UPDATE open_media_connections SET base_url='https://wrong.invalid'",
            "UPDATE generate_tasks SET cost_point=quoted_point WHERE id=1",
            """UPDATE generate_tasks SET pricing_snapshot=jsonb_set(pricing_snapshot,
                 '{settlement_result,usage,provider_cost_cny}', '0') WHERE id=2""",
            "DELETE FROM provider_balance_calls WHERE task_id='GT-audio'",
            "UPDATE open_api_keys SET active=true",
            "UPDATE hs_mm.routes SET enabled=false",
        ):
            # Failure aborts this temporary transaction. Disconnect rolls the mutation back.
            sql("-c", "BEGIN; SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp; " + change,
                "-f", HERE / "_evidence.sql", refusal="Review pilot release")
        print("PASS restricted database name, three-way comparison and 12 counterexamples")
        assert json.loads(sql("-f", HERE / "enable_pilot.sql")) == report
        sql("-f", HERE / "enable_pilot.sql", refusal="Expected clean pre-pilot")
        assert json.loads(sql("-f", HERE / "reconcile.sql")) == report
        assert sql("-c", """SELECT count(*) FROM hs_mm.tariffs t JOIN hs_mm.rates r ON r.tariff_id=t.id
                           WHERE t.side='cost' AND t.sealed AND r.meter='supplier.units'
                             AND r.unit_price=.000001 AND r.required AND r.step=1
                             AND hs_mm.pick_route(t.capability_id)=t.route_id""") == "2"
        assert sql("-c", "SELECT count(*) FROM hs_mm.requests") == "0"
        role = ("-c", "SET ROLE hs_mm_pilot") if with_roles else ()
        sql(*role, "-f", HERE / "verify_captures.sql", refusal="Missing or inconsistent capture")
        sql("-f", HERE / "capture_fixture.sql")
        capture = json.loads(sql(*role, "-f", HERE / "verify_captures.sql"))
        assert capture == {"captures": 1, "rows": 1, "refunded": 0, "inconsistent": 0,
                           "captured_points": 18, "net_points": 18, "procurement_cny": "0.117432"}
        sql("-c", "SELECT hs_mm.apply_wallet(id,'refund',NULL,'test_refund') FROM hs_mm.requests")
        assert json.loads(sql(*role, "-f", HERE / "verify_captures.sql")) == {
            **capture, "refunded": 1, "net_points": 0
        }
        sql("-c", "UPDATE hidata_common.generate_tasks SET pricing_snapshot='{}' WHERE id=4")
        sql(*role, "-f", HERE / "verify_captures.sql", refusal="Missing or inconsistent capture")
        print("PASS captures, full refund retaining supplier cost, empty and inconsistent replay refusal")
        assert sql("-c", """UPDATE hs_mm.channel_health SET state='open',probe_after=now()+interval '1 hour';
                             SELECT count(hs_mm.pick_route(id)) FROM hs_mm.capabilities""") == "0"
        print("PASS two exact receipt routes, no estimated video route, repeat guard, circuit breaker")
    finally:
        if (data / "postmaster.pid").exists():
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", required=True, type=Path)
    parser.add_argument("--with-roles", action="store_true")
    args = parser.parse_args()
    check_helper()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="hsmm-receipts-") as root:
        check_pg(args.bindir.resolve(strict=True), root, args.with_roles)
