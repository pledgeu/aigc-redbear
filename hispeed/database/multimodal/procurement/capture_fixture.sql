-- New synthetic GT in verify.py only. Never reuse a historical wallet, API key or GT.
BEGIN;
SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
DO $$
DECLARE
    app uuid:=gen_random_uuid();
    req uuid:=gen_random_uuid();
    cap bigint;
    channel bigint;
    account bigint;
    route bigint;
    sale bigint;
    procurement bigint;
    attempt bigint;
    stamp timestamptz;
    proof text:=repeat('f',64);
BEGIN
    IF current_database()<>'hsmm_pilot' OR current_setting('listen_addresses')<>''
       OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
           IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.'
    THEN RAISE EXCEPTION 'Laboratory fixture only'; END IF;
    SELECT c.id,r.channel_id,h.account_id,r.id INTO STRICT cap,channel,account,route
      FROM capabilities c JOIN routes r ON c.id=r.capability_id
      JOIN channels h ON h.id=r.channel_id WHERE c.family='image';
    sale:=select_tariff(cap,statement_timestamp(),NULL,NULL);
    procurement:=select_tariff(cap,statement_timestamp(),NULL,route);
    INSERT INTO users(id,account,password_hash,role,status,created_at,updated_at)
         VALUES(2,'fixture_new','!','user',1,now(),now());
    INSERT INTO user_point_accounts(user_id,balance,frozen_balance,created_at,updated_at)
         VALUES(2,100,0,now(),now());
    INSERT INTO open_applications VALUES(app,2,'synthetic',now());
    INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,params,input_files,
        result_summary,pricing_snapshot,quoted_point,cost_point,dispatch_status,dispatch_attempts,
        submitted_at,created_at,updated_at)
    SELECT 4,'GT-replay',2,model_id,task_type,'pending',0,'{}','[]','{}',
           pricing_snapshot||jsonb_build_object('hs_mm',jsonb_build_object(
            'capability',cap,'tariff',sale,'proof',proof)),quoted_point,0,'pending',0,now(),now(),now()
    FROM generate_tasks WHERE id=1;
    INSERT INTO open_generations
    SELECT req,app,NULL,4,public_model,'playground',repeat('a',64),repeat('b',64),snapshot,now()
      FROM open_generations WHERE task_id=1;
    INSERT INTO requests(id,generation_id,application_id,user_id,capability_id,sale_tariff_id,point_value_cny)
    VALUES(req,req,app,2,cap,sale,.01) RETURNING created_at INTO stamp;
    PERFORM apply_wallet(req,'hold');
    UPDATE generate_tasks SET status='processing' WHERE id=4;
    INSERT INTO attempts(request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id)
         VALUES(req,1,cap,route,channel,procurement) RETURNING id INTO attempt;
    UPDATE attempts SET state='succeeded',upstream_id='lab-replay',finished_at=clock_timestamp() WHERE id=attempt;
    INSERT INTO io_items VALUES(stamp,req,1,cap,'in','prompt','text'),(stamp,req,2,cap,'out','result','image');
    INSERT INTO image_usage(accepted_at,request_id,item_no,width_px,height_px) VALUES(stamp,req,2,100,100);
    INSERT INTO cost_receipts VALUES(attempt,account||'/fixture','CNY',.117432,1);
    INSERT INTO bill_lines VALUES(stamp,req,1,attempt,procurement,'supplier.units','base',117432,'upstream',proof);
    PERFORM capture_request(req);
END $$;
COMMIT;
