"""Run wallet design checks locally using a disposable Unix-socket PostgreSQL instance."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from os import environ
from pathlib import Path
from shutil import which
from subprocess import run
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

import psycopg

HERE = Path(__file__).resolve().parent
MARKER = "Disposable hsmm_lab fixture only. Never serve traffic."


@contextmanager
def scratch_postgres(bin_dir):
    env = {k: v for k, v in environ.items() if not k.startswith("PG")}
    with TemporaryDirectory(prefix="hsmm_wallet_", dir="/tmp") as folder:
        def pg(tool, *args):
            run([str(Path(bin_dir) / tool), *args], check=True, env=env)
        pg("initdb", "-D", folder + "/db", "--auth-local=trust", "--auth-host=reject", "-U", "postgres",
           "-E", "UTF8", "--no-locale", "--no-sync")
        pg("pg_ctl", "-D", folder + "/db", "-l", folder + "/log",
           "-o", f"-k {folder} -c listen_addresses='' -c unix_socket_permissions=0700", "-w", "start")
        try:
            db = "hsmm_lab_wallet"
            pg("createdb", "-h", folder, "-U", "postgres", db)
            for file in (HERE.parent / "00_baseline.sql", HERE.parent / "10_catalog.sql",
                         HERE.parent / "20_metering.sql", HERE / "30_wallet.sql", HERE / "fixture_catalog.sql"):
                pg("psql", "-h", folder, "-U", "postgres", "-Xq", "-v", "ON_ERROR_STOP=1", "-d", db, "-f", str(file))
            yield dict(host=folder, port=5432, user="postgres", dbname=db, options="-c search_path=pg_catalog,hs_mm,hidata_common,pg_temp -c statement_timeout=10000")
        finally:
            pg("pg_ctl", "-D", folder + "/db", "-m", "fast", "-w", "stop")


def new_account(c, balance=100, limit=None):
    uid = c.execute("""INSERT INTO users(account,password_hash,role,status,created_at,updated_at)
                       VALUES (%s,'demo','user',1,now(),now()) RETURNING id""", (str(uuid4()),)).fetchone()[0]
    app, family = uuid4(), uuid4()
    c.execute("INSERT INTO user_point_accounts(user_id,balance,frozen_balance,created_at,updated_at) VALUES (%s,%s,0,now(),now())", (uid, balance))
    c.execute("INSERT INTO open_applications VALUES (%s,%s,'wallet test',now())", (app, uid))
    c.execute("INSERT INTO open_api_key_budgets VALUES (%s,%s,%s,now())", (family, app, limit))
    return uid, app, add_key(c, app, family), family


def add_key(c, app, family):
    key = uuid4()
    c.execute("""INSERT INTO open_api_keys(id,application_id,name,prefix,digest,active,created_at,budget_id)
                 VALUES (%s,%s,'fixture','demo',%s,true,now(),%s)""", (key, app, key.hex * 2, family))
    return key


def new_request(c, account, quote, unit="0.01", maximum=None):
    uid, app, key, _ = account
    request = uuid4()
    task_id = c.execute("""INSERT INTO generate_tasks
        (task_id,user_id,model_id,task_type,status,progress,params,input_files,result_summary,pricing_snapshot,
         quoted_point,cost_point,dispatch_status,dispatch_attempts,submitted_at,created_at,updated_at)
        VALUES (%s,%s,1,'text_to_image','pending',0,'{}','[]','{}',
            jsonb_build_object('policy',jsonb_build_object('point_value_cny',%s::text)),%s,
            0,'pending',0,now(),now(),now()) RETURNING id""", ("GT" + request.hex, uid, unit, quote)).fetchone()[0]
    c.execute("""INSERT INTO open_generations(id,application_id,key_id,task_id,public_model,source,
                   idempotency_digest,request_hash,snapshot,created_at)
                 VALUES (%s,%s,%s,%s,'demo-image',%s,%s,%s,'{}',now())""",
              (request, app, key, task_id, "api" if key else "playground", request.hex * 2, request.hex * 2))
    c.execute("""INSERT INTO hs_mm.requests(id,generation_id,user_id,application_id,key_id,point_value_cny,max_points,capability_id,sale_tariff_id)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,1,1)""", (request, request, uid, app, key, Decimal(unit), maximum))
    return request


def apply(c, request, action="hold", points=None, reason=None):
    return c.execute("""SELECT state,charged_points FROM hs_mm.apply_wallet(%s,%s,%s,%s)""",
                     (request, action, points, reason)).fetchone()


def claim(c, request):
    assert c.execute("""UPDATE generate_tasks t SET status='processing',started_at=clock_timestamp()
                         FROM open_generations g WHERE g.task_id=t.id AND g.id=%s AND t.status='pending'""",
                     (request,)).rowcount == 1


def wallet(c, account):
    return c.execute("SELECT balance,frozen_balance FROM user_point_accounts WHERE user_id=%s", (account[0],)).fetchone()


def reject(c, pattern, operation):
    try:
        with c.transaction():
            operation()
    except psycopg.Error as exc:
        if pattern not in str(exc):
            raise
    else:
        raise AssertionError(f"expected rejection: {pattern}")


def concurrent(params, funcs):
    barrier = Barrier(len(funcs))

    def worker(fn):
        try:
            with psycopg.connect(**params) as session:
                barrier.wait(timeout=10)
                value = fn(session)
            return value
        except psycopg.Error as exc:
            return exc.diag.message_primary

    with ThreadPoolExecutor(max_workers=len(funcs)) as pool:
        return list(pool.map(worker, funcs))


def verify(params):
    with psycopg.connect(**params, autocommit=True) as c:
        assert c.info.dbname.startswith("hsmm_lab_")
        assert c.execute("SELECT obj_description('public.hispeed_schema_version'::regclass,'pg_class')").fetchone()[0] == MARKER

        account = new_account(c)
        request = new_request(c, account, 60)
        same = concurrent(params, [lambda db: apply(db, request)] * 8)
        assert same == [("held", 0)] * 8 and wallet(c, account) == (40, 60), same
        reject(c, "not executing", lambda: apply(c, request, "capture", 1))
        claim(c, request)
        captures = concurrent(params, [lambda db: apply(db, request, "capture", 37)] * 8)
        assert captures == [("captured", 37)] * 8 and wallet(c, account) == (63, 0), captures
        reject(c, "conflict", lambda: apply(c, request, "capture", 35))
        reject(c, "not held", lambda: apply(c, request, "release", reason="failed"))
        refunds = concurrent(params, [lambda db: apply(db, request, "refund", reason="failed_delivery")] * 4)
        assert refunds == [("refunded", 37)] * 4 and wallet(c, account) == (100, 0), refunds
        reject(c, "conflict", lambda: apply(c, request, "refund", reason="changed"))
        assert apply(c, request, "capture", 37) == ("refunded", 37)
        assert c.execute("SELECT count(*),sum(delta_available),sum(delta_frozen) FROM reservation_events WHERE request_id=%s",
                         (request,)).fetchone() == (3, 0, 0)
        reject(c, "immutable", lambda: c.execute("DELETE FROM reservation_events WHERE request_id=%s", (request,)))
        reject(c, "immutable", lambda: c.execute("UPDATE reservations SET state='held',calculated_points=NULL,charged_points=0 WHERE request_id=%s", (request,)))

        for limit, balance, error in [(None, 100, "insufficient available or frozen points"),
                                      ("1.00", 200, "key_spend_limit_exceeded")]:
            race = new_account(c, balance, limit)

            def compete(db):
                winner = new_request(db, race, 60)
                apply(db, winner)
                return winner

            outcomes = concurrent(params, [compete] * 6)
            assert outcomes.count(error) == 5 and wallet(c, race) == (balance - 60, 60), outcomes
            winner = next(x for x in outcomes if x != error)
            assert c.execute("SELECT count(*) FROM open_generations WHERE application_id=%s", (race[1],)).fetchone()[0] == 1
            assert apply(c, winner, "release", reason="cancelled") == ("released", 0)
            assert wallet(c, race) == (balance, 0)

        owner = new_account(c, 1000, "1.00")
        first = new_request(c, owner, 1, "0.500000000000000000000000001")
        apply(c, first)
        c.execute("UPDATE open_api_keys SET active=false WHERE id=%s", (owner[2],))
        replacement = (owner[0], owner[1], add_key(c, owner[1], owner[3]), owner[3])
        reject(c, "key_spend_limit_exceeded", lambda: apply(c, new_request(c, replacement, 50)))
        assert apply(c, first, "release", reason="failed") == ("released", 0)
        second = new_request(c, replacement, 100)
        apply(c, second)
        claim(c, second)
        assert apply(c, second, "capture", 130) == ("captured", 100)
        assert wallet(c, owner) == (900, 0)
        reject(c, "key_spend_limit_exceeded", lambda: apply(c, new_request(c, replacement, 1)))
        reject(c, "credential", lambda: apply(c, new_request(c, owner, 1)))
        reject(c, "invalid quote", lambda: apply(c, new_request(c, account, 60, maximum=59)))
        reject(c, "exact_amount", lambda: apply(c, new_request(c, account, 10, unit="NaN")))
        reject(c, "credential", lambda: apply(c, new_request(c, (account[0], owner[1], replacement[2], owner[3]), 1)))
        reject(c, "invalid wallet command", lambda: apply(c, request, "capture", -1))

        # The open API can observe non-GT traffic, but it cannot use this path for a paid hold.
        probe = uuid4()
        c.execute("""INSERT INTO hs_mm.requests(id,user_id,application_id,capability_id,sale_tariff_id,point_value_cny)
                     VALUES (%s,%s,%s,1,1,.01)""", (probe, account[0], account[1]))
        reject(c, "no rows", lambda: apply(c, probe))

        bad = new_account(c)

        def expire_before_hold():
            revoked = new_request(c, bad, 5)
            c.execute("""INSERT INTO key_validity(key_id,created_at,expires_at)
                         VALUES (%s,now()-interval '2 days',now()-interval '1 day')""", (bad[2],))
            apply(c, revoked)

        reject(c, "invalid_api_key", expire_before_hold)
        assert wallet(c, bad) == (100, 0)

        # A malformed direct write cannot bypass the deferred event-chain validation.
        def incomplete_hold():
            item = new_request(c, account, 10)
            c.execute("""INSERT INTO reservations(request_id,task_id,user_id,quoted_points,point_value_cny)
                         SELECT id,task_id,%s,10,.01 FROM open_generations WHERE id=%s""", (account[0], item))
        reject(c, "event chain", incomplete_hold)

        uncertain = new_account(c)
        for terminal in ("failed", "succeeded"):
            item = new_request(c, uncertain, 15)
            apply(c, item)
            claim(c, item)
            attempt = c.execute("""INSERT INTO attempts(request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id)
                                   VALUES (%s,1,1,1,1,2) RETURNING id""", (item,)).fetchone()[0]
            c.execute("UPDATE attempts SET state='unknown' WHERE id=%s", (attempt,))
            reject(c, "not reconciled", lambda: apply(c, item, "release", reason="timeout"))
            reject(c, "not reconciled", lambda: apply(c, item, "capture", 15))
            assert wallet(c, uncertain) == (85, 15)
            c.execute("UPDATE attempts SET state=%s,finished_at=clock_timestamp() WHERE id=%s", (terminal, attempt))
            if terminal == "failed":
                reject(c, "not reconciled", lambda: apply(c, item, "capture", 15))
                assert apply(c, item, "release", reason="failed") == ("released", 0)
            else:
                reject(c, "not reconciled", lambda: apply(c, item, "release", reason="timeout"))
                assert apply(c, item, "capture", 15) == ("captured", 15)

        regular = new_account(c)
        one = new_request(c, regular, 30)
        apply(c, one)
        claim(c, one)
        results = concurrent(params, [lambda db: apply(db, one, "capture", 25),
                                      lambda db: apply(db, one, "release", reason="failed")])
        assert results.count("not held") == 1, results
        assert wallet(c, regular) == ((75, 0) if ("captured", 25) in results else (100, 0)), results
        assert c.execute("SELECT count(*) FROM reservation_events WHERE request_id=%s", (one,)).fetchone()[0] == 2

        web = new_account(c)
        with c.transaction():
            zero = new_request(c, (web[0], web[1], None, None), 0)
            apply(c, zero)
            claim(c, zero)
            assert apply(c, zero, "capture", 8) == ("captured", 0)
        assert wallet(c, web) == (100, 0)
        assert c.execute("SELECT count(*) FROM point_transactions WHERE user_id=%s", (web[0],)).fetchone()[0] == 0

        mixed = new_account(c)
        for count, days in [(30, 15), (40, 30)]:
            c.execute("""INSERT INTO point_transactions(user_id,transaction_no,transaction_type,change_amount,balance_after,metadata,created_at)
                         VALUES (%s,%s,'membership',%s,100,
                             jsonb_build_object('lot_remaining',%s::int,'lot_expires_at',now()+%s*interval '1 day'),now())""",
                      (mixed[0], uuid4().hex, count, count, days))

        def lots():
            rows = c.execute("""SELECT (metadata->>'lot_remaining')::int FROM point_transactions
                                WHERE user_id=%s AND transaction_type='membership' ORDER BY id""", (mixed[0],))
            return [x for x, in rows]

        hold = new_request(c, mixed, 90)
        apply(c, hold)
        assert lots() == [0, 0]
        claim(c, hold)
        apply(c, hold, "capture", 35)
        assert lots() == [0, 35] and wallet(c, mixed) == (65, 0)
        apply(c, hold, "refund", reason="delivery_failed")
        assert lots() == [30, 40] and wallet(c, mixed) == (100, 0)
        c.execute("""UPDATE point_transactions SET metadata=jsonb_set(metadata,'{lot_expires_at}',to_jsonb(now()-interval '1 day'))
                     WHERE user_id=%s AND transaction_type='membership'""", (mixed[0],))
        reject(c, "invalid or expired", lambda: apply(c, new_request(c, mixed, 15)))
        assert lots() == [30, 40] and wallet(c, mixed) == (100, 0)
        print("PASS", c.execute("SELECT version()").fetchone()[0])
        print("8 concurrent holds, 8 captures, 4 refunds, 6-way balance + key races, capture vs release, rotation, replay, caps, owner and lot checks")
        print("Non-GT, expired key, missing event, unknown/failed/successful attempts verified")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not disable assertions")
    # Do not inherit a service definition or alternate network endpoint in libpq.
    for name in tuple(environ):
        if name.startswith("PG"):
            del environ[name]
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=Path(which("initdb") or "initdb").parent)
    with scratch_postgres(parser.parse_args().bin) as params:
        verify(params)
