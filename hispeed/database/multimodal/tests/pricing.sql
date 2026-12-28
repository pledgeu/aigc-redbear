-- 套餐价与实际回执倍率，时间换价不追溯，销售按整单上取整，采购按分钟块上取整。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
SET LOCAL plpgsql.check_asserts=on;
DO $$
DECLARE q uuid:=md5('audio-test')::uuid; a bigint; stamp timestamptz; r reservations;
BEGIN
 IF current_database() !~ '^hsmm_lab_' OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
    IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.' THEN RAISE EXCEPTION 'Lab only'; END IF;
 INSERT INTO capabilities(id,publication_id,version,family,operation,execution) VALUES(12,1,1,'audio','asr','sync');
 INSERT INTO ports VALUES(12,'in','source','audio',1,1),(12,'out','transcript','text',1,1);
 UPDATE capabilities SET enabled=true WHERE id=12;
 INSERT INTO routes(id,capability_id,provider_id,channel_id,provider_model_id,enabled) VALUES (12,12,1,1,1,true);
 INSERT INTO plans(id,code,name,monthly_points,price_amount,currency,max_concurrent_tasks,features,status,created_at,updated_at)
 VALUES (5,'vip','VIP',100,6,'CNY',2,'{}',1,now(),now());
 INSERT INTO tariffs(id,capability_id,side,plan_id,currency,multiplier,starts_at,sealed)
 VALUES (11,12,'sale',NULL,'CNY',2,now()-interval '1 minute',true),
        (12,12,'sale',5,'CNY',1.5,now()-interval '1 hour',true),
        (13,12,'sale',5,'CNY',1.6,now()+interval '1 day',true);
 ASSERT select_tariff(12,now(),5,NULL)=12 AND select_tariff(12,now()+interval '1 day',5,NULL)=13
    AND select_tariff(12,now(),NULL,NULL)=11;
 INSERT INTO tariffs(id,capability_id,side,route_id,currency,starts_at) VALUES(14,12,'cost',12,'USD',now()-interval '1 day');
 INSERT INTO rates VALUES(14,'audio.in_ms','base',60000,.005,true),(14,'audio.in_tokens','base',1000,.01,false);
 UPDATE tariffs SET sealed=true WHERE id=14;
 INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,params,input_files,result_summary,
    pricing_snapshot,quoted_point,cost_point,dispatch_status,dispatch_attempts,submitted_at,created_at,updated_at)
 SELECT 8,'GT-audio',1,1,'asr','pending',0,params,input_files,result_summary,pricing_snapshot,20,0,'pending',0,now(),now(),now()
 FROM generate_tasks WHERE id=1;
 INSERT INTO open_generations SELECT q,application_id,key_id,8,'x',source,repeat('f',64),request_hash,snapshot,now()
 FROM open_generations WHERE task_id=1;
 BEGIN
   INSERT INTO requests(id,generation_id,application_id,user_id,key_id,capability_id,plan_id,sale_tariff_id,point_value_cny)
      SELECT q,q,application_id,1,key_id,12,5,12,.01 FROM open_generations WHERE id=q;
   RAISE EXCEPTION 'Fake plan accepted';
 EXCEPTION WHEN raise_exception THEN IF SQLERRM NOT LIKE 'Owner, credential%' THEN RAISE; END IF; END;
 INSERT INTO user_subscriptions(user_id,plan_id,status,started_at,metadata,created_at,updated_at)
    VALUES(1,5,'active',now()-interval '1 day','{}',now(),now());
 INSERT INTO requests(id,generation_id,application_id,user_id,key_id,capability_id,plan_id,sale_tariff_id,point_value_cny)
    SELECT q,q,application_id,1,key_id,12,5,12,.01 FROM open_generations WHERE id=q RETURNING created_at INTO stamp;
 PERFORM apply_wallet(q,'hold');
 UPDATE generate_tasks SET status='processing',started_at=clock_timestamp() WHERE id=8;
 INSERT INTO attempts(request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id)
    VALUES(q,1,12,12,1,14) RETURNING id INTO a;
 UPDATE attempts SET state='succeeded',finished_at=clock_timestamp() WHERE id=a;
 INSERT INTO io_items VALUES(stamp,q,1,12,'in','source','audio'),(stamp,q,2,12,'out','transcript','text');
 BEGIN
   PERFORM capture_request(q);
   RAISE EXCEPTION 'Missing media accepted';
 EXCEPTION WHEN raise_exception THEN IF SQLERRM <> 'Missing media measurement' THEN RAISE; END IF; END;
 INSERT INTO audio_usage(accepted_at,request_id,item_no,duration_ms) VALUES(stamp,q,1,61000);
 INSERT INTO bill_lines VALUES(stamp,q,1,a,14,'audio.in_ms','base',61000,'platform','media-probe');
 BEGIN
   INSERT INTO bill_lines VALUES(stamp,q,2,a,14,'audio.in_tokens','base',1,'platform','invalid');
   RAISE EXCEPTION 'Invented audio token accepted';
 EXCEPTION WHEN raise_exception THEN IF SQLERRM <> 'Meter origin mismatch' THEN RAISE; END IF; END;
 ASSERT (SELECT amount=.01 FROM line_amounts WHERE request_id=q);
 BEGIN
   PERFORM capture_request(q);
   RAISE EXCEPTION 'Unconfirmed supplier cost accepted';
 EXCEPTION WHEN no_data_found THEN NULL; END;
 INSERT INTO cost_receipts VALUES(a,'1/asr-1','USD',.01,7);
 SELECT * INTO STRICT r FROM capture_request(q);
 ASSERT r.calculated_points=11 AND r.charged_points=11;
END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
