BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
DO $$ BEGIN
 IF current_database() !~ '^hsmm_lab_' OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
    IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.' THEN RAISE EXCEPTION 'Lab only'; END IF;
END $$;
INSERT INTO users(id,account,password_hash,role,status,created_at,updated_at) VALUES (1,'demo','!','user',1,now(),now());
INSERT INTO user_point_accounts(user_id,balance,frozen_balance,created_at,updated_at) VALUES(1,100,0,now(),now());
INSERT INTO open_applications VALUES ('00000000-0000-0000-0000-000000000001',1,'alpha',now()),
                                     ('00000000-0000-0000-0000-000000000002',1,'beta',now());
INSERT INTO open_api_key_budgets VALUES(md5('budget')::uuid,'00000000-0000-0000-0000-000000000001',1,now());
INSERT INTO open_api_keys VALUES(md5('key')::uuid,'00000000-0000-0000-0000-000000000001','demo','synthetic',repeat('0',64),true,now(),NULL,md5('budget')::uuid);
INSERT INTO ai_providers VALUES(1,'p1','alpha','image','{}',1,now(),now()),(2,'p2','beta','image','{}',1,now(),now());
INSERT INTO ai_models VALUES(1,1,'img','X','image','["text","image"]','["image"]','{}','{}',1,now(),now());
INSERT INTO open_model_publications VALUES(1,'x',1,'text_to_image',NULL,NULL,'X','','{}','{}','{}',1,true,'{}',now(),now());
INSERT INTO open_model_publication_versions VALUES(1,1,1,NULL,NULL,1,'{}',now());
INSERT INTO capabilities(id,publication_id,version,family,operation,execution) VALUES (1,1,1,'image','generate','async');
INSERT INTO ports VALUES(1,'in','prompt','text',1,1),(1,'in','reference','image',0,4),(1,'out','result','image',1,4);
UPDATE capabilities SET enabled=true WHERE id=1;
INSERT INTO provider_accounts VALUES (1,1,'alpha',true),(2,2,'beta',true);
INSERT INTO provider_models VALUES (1,1,'image-v1','1'),(2,2,'other-v1','1');
INSERT INTO channels(id,provider_id,account_id,code,revision,endpoint,protocol,secret_ref,state)
 VALUES (1,1,1,'primary',1,'https://example.invalid','native','vault/demo/1','enabled'),
        (2,2,2,'backup',1,'https://example.invalid','native','vault/demo/2','enabled');
INSERT INTO channel_health(channel_id,state) VALUES(1,'healthy'),(2,'healthy');
INSERT INTO routes(id,capability_id,provider_id,channel_id,provider_model_id,priority,enabled)
 VALUES (1,1,1,1,1,10,true),(2,1,2,2,2,20,true);
INSERT INTO tariffs(id,capability_id,side,route_id,currency,starts_at)
 VALUES(1,1,'sale',NULL,'CNY',now()-interval '1 hour'),(2,1,'cost',1,'USD',now()-interval '1 hour'),
       (3,1,'cost',2,'CNY',now()-interval '1 hour');
INSERT INTO rates VALUES (1,'image.out','hd',1,.061,true),(1,'api.calls','base',1,.001,true),
 (2,'image.out','hd',1,.005,true),(3,'image.out','hd',1,.05,true);
UPDATE tariffs SET sealed=true;
INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,params,input_files,result_summary,
 pricing_snapshot,quoted_point,cost_point,dispatch_status,dispatch_attempts,submitted_at,created_at,updated_at)
SELECT i,'GT-demo-'||i,1,1,'text_to_image','pending',0,'{}','[]','{}',
 '{"policy":{"point_value_cny":"0.01","settlement_overage_policy":"cap_at_quote"}}',20,0,'pending',0,now(),now(),now()
 FROM generate_series(1,3) i;
INSERT INTO open_generations(id,application_id,key_id,task_id,public_model,source,idempotency_digest,request_hash,snapshot,created_at)
SELECT ('10000000-0000-0000-0000-00000000000'||i)::uuid,'00000000-0000-0000-0000-000000000001',md5('key')::uuid,
 i,'x','api',repeat(i::text,64),repeat('a',64),'{}',now() FROM generate_series(1,3) i;
INSERT INTO requests(id,generation_id,application_id,user_id,key_id,capability_id,sale_tariff_id,point_value_cny,max_points)
 SELECT id,id,application_id,1,key_id,1,1,.01,20 FROM open_generations;
SELECT state FROM apply_wallet('10000000-0000-0000-0000-000000000001','hold');
INSERT INTO attempts(id,request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id)
 VALUES(1,'10000000-0000-0000-0000-000000000001',1,1,1,1,2);
UPDATE attempts SET state='succeeded',upstream_id='remote-1',finished_at=clock_timestamp() WHERE id=1;
SELECT setval(pg_get_serial_sequence('hs_mm.attempts','id'),(SELECT max(id) FROM attempts));
COMMIT;
