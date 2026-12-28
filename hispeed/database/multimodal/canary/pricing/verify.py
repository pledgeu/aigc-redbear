"""Exercise production-shaped SQL in a new temporary cluster; never accepts a site DSN."""

import argparse
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from ...verify import DDL


HERE = Path(__file__).resolve().parent
MM = HERE.parents[1]
SHADOW = MM.parents[1] / "deploy/releases/20261216-mm-db"


def run(bin_path, root):
    db = "hsmm_lab_receipts"
    pg = root / "pg"
    env = dict(PATH=f"{bin_path}:/usr/bin:/bin", LC_ALL="C", HOME=str(root), PGPASSFILE="/dev/null")
    conn = ["-h", root, "-p", "55488", "-U", "lab_owner"]
    app, key, budget = uuid4(), uuid4(), uuid4()

    def command(tool, *args, refusal=None):
        result = subprocess.run([bin_path / tool, *args], env=env, text=True, capture_output=True)
        if refusal is not None:
            if not result.returncode or refusal not in result.stderr:
                raise RuntimeError(f"Missing {refusal}: {result.stdout} {result.stderr}")
        elif result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        return result.stdout.strip()

    def sql(*args, database=None, login=None, **kwargs):
        return command(
            "psql",
            *conn,
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            login or "lab_owner",
            "-d",
            database or db,
            "-v",
            f"target_db={db}",
            "-v",
            "qa_user=2",
            "-v",
            f"qa_app={app}",
            "-v",
            f"qa_key={key}",
            *args,
            **kwargs,
        )

    def rename(to):
        nonlocal db
        sql("-c", f"ALTER DATABASE {db} RENAME TO {to}", database="postgres")
        db = to

    def order(slot, number, mutate="", extra="", **kwargs):
        charge = 44 if slot == "image" else 2
        old = 1 if slot == "image" else 2
        req = uuid4()
        query = f"""
          BEGIN;
          SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
          INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,params,input_files,
              result_summary,pricing_snapshot,quoted_point,cost_point,dispatch_status,dispatch_attempts,
              submitted_at,created_at,updated_at)
          SELECT {number},'GT{number}',2,model_id,task_type,'pending',0,'{{}}','[]','{{}}',
                 pricing_snapshot||jsonb_build_object('hs_mm',jsonb_build_object(
                  'capability',capability_id,'tariff',sale_tariff_id)),{charge},0,'pending',0,now(),now(),now()
          FROM generate_tasks CROSS JOIN canary_slots WHERE id={old} AND slot='{slot}';
          INSERT INTO open_generations
          SELECT '{req}','{app}','{key}',{number},public_model,'api',md5('{req}'),repeat('d',64),snapshot,now()
          FROM open_generations WHERE task_id={old};
          {mutate}
          INSERT INTO requests(id,generation_id,application_id,user_id,key_id,capability_id,
             sale_tariff_id,point_value_cny,max_points)
          SELECT '{req}','{req}','{app}',2,'{key}',capability_id,sale_tariff_id,.01,{charge}
          FROM canary_slots WHERE slot='{slot}';
          SELECT state FROM apply_wallet('{req}','hold');
          INSERT INTO task_control(task_id,deadline_at) VALUES({number},now()+interval '10 minutes');
          {extra}
          COMMIT;
        """
        return sql("-c", query, login="hs_login_pilot", **kwargs)

    def claim(slot, pk, **kwargs):
        return sql(
            "-c",
            f"SELECT work FROM hs_mm.claim_task({pk},(SELECT route_id FROM hs_mm.canary_slots WHERE slot='{slot}'))",
            login="hs_login_pilot",
            **kwargs,
        )

    def settle(pk, media_type):
        sql(
            "-c",
            f"""
          BEGIN;
          SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
          DO $$
          DECLARE req uuid; cap bigint; aid bigint; tid bigint; acct bigint; stamp timestamptz;
              job text:='test-'||{pk}; price numeric; fid bigint;
          BEGIN
             SELECT q.id,q.capability_id,a.id,a.cost_tariff_id,h.account_id,q.created_at,
                  (t.pricing_snapshot#>>'{{settlement_result,provider_cost_cny}}')::numeric
             INTO STRICT req,cap,aid,tid,acct,stamp,price
             FROM requests q JOIN reservations r ON r.request_id=q.id
             JOIN attempts a ON a.request_id=q.id JOIN channels h ON h.id=a.channel_id
             JOIN generate_tasks t ON t.id=r.task_id WHERE t.id={pk};
             UPDATE generate_tasks SET status='processing',provider_task_id=job,
                 pricing_snapshot=jsonb_set(pricing_snapshot,'{{hs_mm,proof}}','"fixture"') WHERE id={pk};
             UPDATE attempts SET state='succeeded',upstream_id=job,finished_at=clock_timestamp() WHERE id=aid;
             INSERT INTO io_items VALUES(stamp,req,1,cap,'in','prompt','text'),(stamp,req,2,cap,'out','result','{media_type}');
             IF '{media_type}'='audio' THEN
               INSERT INTO audio_usage(accepted_at,request_id,item_no,duration_ms,sample_rate_hz) VALUES(stamp,req,2,4220,24000);
             ELSE
               INSERT INTO image_usage(accepted_at,request_id,item_no,width_px,height_px) VALUES(stamp,req,2,2688,1512);
             END IF;
             INSERT INTO cost_receipts VALUES(aid,acct||'/'||job,'CNY',price,1);
             INSERT INTO bill_lines VALUES(stamp,req,1,aid,tid,'supplier.units','base',(price*1000000)::bigint,'upstream','fixture');
             PERFORM capture_request(req);
             INSERT INTO files(user_id,file_name,file_type,file_size,storage_type,storage_path,metadata,status,created_at)
             VALUES(2,'test','{media_type}',100,'oss',job,'{{}}',1,now()) RETURNING id INTO fid;
             INSERT INTO generate_task_outputs(generation_task_pk,user_id,output_type,file_id,metadata,sort_order,created_at)
             VALUES({pk},2,'{media_type}',fid,'{{}}',1,now());
             INSERT INTO file_policies(file_id,application_id,origin_generation_id,access_mode,state)
             VALUES(fid,'{app}',req,'application','ready');
             INSERT INTO request_files VALUES(req,'out','result',1,fid);
             UPDATE task_control SET step='done',lease_token=NULL,lease_until=NULL WHERE task_id={pk};
          END $$;
          COMMIT;""",
            login="hs_login_pilot",
        )

    print(command("postgres", "--version"))
    command(
        "initdb",
        "-D",
        pg,
        "-U",
        "lab_owner",
        "--auth-local=trust",
        "--auth-host=reject",
        "--no-locale",
        "-E",
        "UTF8",
    )
    try:
        command(
            "pg_ctl",
            "-w",
            "-D",
            pg,
            "-l",
            root / "server.log",
            "-o",
            f"-h '' -k {root} -p 55488 -c unix_socket_permissions=0700",
            "start",
        )
        command("createdb", *conn, db)
        for name in DDL:
            sql("-f", MM / (name + ".sql"))
        sql("-f", MM / "procurement/fixture.sql")
        rename("hispeed_clone")
        sql("-f", SHADOW / "shadow.sql", "-f", SHADOW / "video_shadow.sql")
        sql("-f", HERE / "enable.sql", refusal="Unexpected canary target")
        rename("hsmm_canary")
        sql("-f", MM / "roles/install.sql")
        sql(
            "-c",
            f"""
          SET search_path=pg_catalog,hidata_common,pg_temp;
          CREATE ROLE hs_login_pilot LOGIN INHERIT;
          GRANT hs_mm_pilot TO hs_login_pilot WITH SET FALSE;
          GRANT SELECT(base_url) ON open_media_connections TO hs_login_pilot;
          GRANT SELECT(endpoint,secret_ref) ON hs_mm.channels TO hs_login_pilot;
          INSERT INTO users(id,account,password_hash,role,status,created_at,updated_at)
          VALUES(2,'hsverify_mm_lab','!','user',1,now(),now());
          INSERT INTO open_applications VALUES('{app}',2,'lab',now());
          INSERT INTO open_api_key_budgets VALUES('{budget}','{app}',.46,now());
          INSERT INTO open_api_keys VALUES('{key}','{app}','lab','demo',repeat('1',64),true,now(),NULL,'{budget}');
          INSERT INTO user_point_accounts(user_id,balance,frozen_balance,created_at,updated_at) VALUES(2,46,0,now(),now());
        """,
        )
        sql("-v", "qa_user=1", "-f", HERE / "enable.sql", refusal="fresh internal identity")
        sql("-f", HERE / "enable.sql")
        sql("-f", HERE / "verify.sql")
        sql("-f", HERE / "enable.sql", refusal="previous activation")
        sql("-v", "qa_key=" + str(uuid4()), "-f", HERE / "disable.sql", refusal="Mismatched canary")
        command("createdb", *conn, "-T", db, "hsmm_rollback")
        rename("hsmm_hold")
        db = "hsmm_rollback"
        rename("hsmm_canary")
        sql("-f", HERE / "rollback.sql", "-f", HERE / "rollback.sql", "-f", HERE / "verify.sql")
        assert sql("-c", "SELECT has_table_privilege('hs_mm_pilot','hs_mm.canary_slots','SELECT')") == "f"
        rename("hsmm_rollback")
        db = "hsmm_hold"
        rename("hsmm_canary")
        print("PASS activation, identity mismatch, refusal of repeated enable, no-order rollback")
        order(
            "audio",
            4,
            mutate="UPDATE generate_tasks SET pricing_snapshot='{}' WHERE id=4;",
            refusal="price or order mismatch",
        )
        assert order("fault", 4) == "held"
        claim("fault", 4, refusal="Forbidden canary dispatch")
        assert (
            sql(
                "-c",
                """BEGIN;
           SELECT state FROM hs_mm.apply_wallet((SELECT request_id FROM hs_mm.reservations WHERE task_id=4),
               'release',NULL,'internal_fault');
           UPDATE hs_mm.task_control SET step='done',next_run_at=NULL WHERE task_id=4;
           COMMIT; SELECT balance,frozen_balance FROM hidata_common.user_point_accounts WHERE user_id=2""",
                login="hs_login_pilot",
            )
            == "released\n46|0"
        )
        order("fault", 5, refusal="canary_request_once")
        assert order("audio", 5) == "held"
        assert order("image", 6) == "held"
        assert (
            sql("-c", "SELECT balance,frozen_balance FROM hidata_common.user_point_accounts WHERE user_id=2")
            == "0|46"
        )
        assert claim("audio", 5) == "submit"
        assert not claim("audio", 5)
        order("image", 7, refusal="canary_request_once")
        sql(
            "-c",
            "UPDATE hidata_common.open_media_connections SET base_url='https://wrong.invalid' WHERE task_type='text_to_image'",
        )
        claim("image", 6, refusal="channel or release changed")
        sql(
            "-c",
            "UPDATE hidata_common.open_media_connections SET base_url='https://example.invalid' WHERE task_type='text_to_image'",
        )
        assert claim("image", 6) == "submit"
        sql("-f", HERE / "rollback.sql", refusal="Already admitted")
        sql(
            "-f",
            HERE / "verify.sql",
            "-f",
            HERE / "disable.sql",
            "-f",
            HERE / "disable.sql",
            "-f",
            HERE / "verify.sql",
        )
        assert sql("-c", "SELECT count(*) FROM hs_mm.audit_events WHERE event='canary_disable'") == "3"
        assert sql("-c", "SELECT count(*) FROM hs_mm.attempts") == "2"
        order("image", 7, refusal="Canary closed")
        print(
            "PASS denied dispatch for fault, release, 46 point cap, duplicate refusal, connector mismatch, drain"
        )
        sql("-f", HERE / "verify_results.sql", refusal="Review slot count")
        settle(5, "audio")
        settle(6, "image")
        sql("-f", HERE / "verify_results.sql")
        sql("-v", "require_sync=on", "-f", HERE / "verify_results.sql", refusal="Review slot count")
        sql(
            "-c",
            """
            SET search_path=pg_catalog,hidata_common,pg_temp;
            UPDATE users SET status=2 WHERE id=2;
            UPDATE open_api_keys SET active=false;
            INSERT INTO provider_balance_calls
            SELECT task_id,'open_media_v1','test','lab',provider_task_id,status,true,
             (pricing_snapshot#>>'{settlement_result,provider_cost_cny}')::numeric,
             'settled',false,0,now(),now()
            FROM generate_tasks WHERE user_id=2 AND status='success';""",
        )
        print(sql("-v", "require_sync=on", "-f", HERE / "verify_results.sql"))
        sql(
            "-c",
            "UPDATE hidata_common.provider_balance_calls SET cost_cny=0",
            "-v",
            "require_sync=on",
            "-f",
            HERE / "verify_results.sql",
            refusal="Review slot count",
        )
        print("PASS post-disable settlement, independent supplier sync and tamper checks")
    finally:
        if (pg / "postmaster.pid").exists():
            command("pg_ctl", "-D", pg, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not use -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hs-canary-", dir="/tmp") as tmp:
        run(args.bindir.resolve(strict=True), Path(tmp))
