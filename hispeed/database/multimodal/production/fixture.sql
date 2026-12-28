\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
DO $$
BEGIN
 IF current_database()<>'hsmm_canary' OR current_setting('listen_addresses')<>'' OR inet_server_addr() IS NOT NULL
  OR current_user<>'hsmm_stage_owner' OR (SELECT count(*) FROM generate_tasks)<>1
 THEN RAISE EXCEPTION 'Disposable private Django lab only'; END IF;
END $$;
INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,prompt,params,input_files,
  result_summary,pricing_snapshot,quoted_point,cost_point,dispatch_status,dispatch_attempts,
  submitted_at,created_at,updated_at,provider_task_id)
SELECT i,'GT-lab-'||i,1,CASE WHEN i=104 THEN 1 END,
       CASE WHEN i=101 THEN 'text_to_video' WHEN i=104 THEN 'text_to_image' ELSE 'text_to_text' END,
       CASE WHEN i=104 THEN 'pending' ELSE 'success' END,0,'private-marker',
       '{"resolution":"480p","ratio":"adaptive","duration":4,"seed":-1,"watermark":false,"safety_identifier":"private-marker"}',
       CASE WHEN i=103 THEN '[{"file_type":"audio","duration":4.056,"public_url":"private-marker"}]'::jsonb
            WHEN i=101 THEN '[{"file_type":"image","media_info":{"width":512}},{"file_type":"video","duration":"corrupt"}]'::jsonb
            ELSE '[]'::jsonb END,
       CASE WHEN i=101 THEN '{"provider_name":"osprey","provider_metadata":{"seedance_channel":"osprey","resolution":"480p","ratio":"427:240","duration":5,"seed":322,"output_format":"private-marker"}}'::jsonb
            ELSE '{}'::jsonb END,
       '{"policy":{"point_value_cny":"0.01"}}',CASE WHEN i=101 THEN 308 WHEN i=104 THEN 7 ELSE 0 END,
       CASE WHEN i=101 THEN 283 ELSE 0 END,'pending',0,now(),now(),now(),
       CASE WHEN i=101 THEN 'private-marker' END FROM generate_series(101,104) i;
INSERT INTO open_generations(id,application_id,key_id,task_id,public_model,source,idempotency_digest,request_hash,snapshot,created_at)
SELECT md5('bridge'||i)::uuid,application_id,key_id,i,
       CASE WHEN i=101 THEN 'doubao-seedance-2-5-260628' WHEN i=104 THEN 'x' ELSE 'synthetic' END,
       'api',md5('bridge'||i),repeat('d',64),'{"release":{"provider_code":"dreamkey"}}',now()
FROM open_generations CROSS JOIN generate_series(101,104) i;
INSERT INTO point_transactions(user_id,transaction_no,transaction_type,change_amount,balance_after,
       related_type,related_id,metadata,created_at)
VALUES (1,'demo-charge','task_cost',-308,692,'generate_task',101,'{"status":"settled"}',now()),
       (1,'demo-adjust','task_adjustment',25,717,'generate_task',101,'{}',now());
UPDATE user_point_accounts SET balance=717 WHERE user_id=1;
INSERT INTO provider_balance_calls(task_id,provider_code,model_code,model_name,provider_request_id,status,billable,
   cost_cny,cost_source,manual_override,debited_cny,occurred_at,updated_at)
VALUES ('GT-lab-101','osprey','synthetic','demo','private-marker','success',true,1.7654,'estimated',false,0,now(),now());
INSERT INTO generate_task_outputs(generation_task_pk,user_id,output_type,metadata,sort_order,created_at)
VALUES (101,1,'video','{"duration":4.04,"url":"private-marker","width":640,"height":640}',0,now()),
       (101,1,'image','{"width":640,"height":640}',1,now()),
       (104,1,'image','{"width":128,"height":128}',0,now());
INSERT INTO capabilities(id,publication_id,version,family,operation,execution,profile)
VALUES (104,1,1,'image','generate','async','native_tx_v1');
INSERT INTO ports(capability_id,direction,role,modality,min_count,max_count)
VALUES(104,'in','prompt','text',1,1),(104,'out','result','image',1,1);
UPDATE capabilities SET enabled=true WHERE id=104;
INSERT INTO tariffs(id,capability_id,side,currency,starts_at,multiplier,sealed)
VALUES(104,104,'sale','CNY',now()-interval '1 hour',1.5,true);
INSERT INTO requests(id,generation_id,application_id,key_id,user_id,capability_id,sale_tariff_id,point_value_cny,max_points)
SELECT id,id,application_id,key_id,1,104,104,0.01,7 FROM open_generations WHERE task_id=104;
SELECT state FROM apply_wallet(md5('bridge104')::uuid,'hold');
COMMIT;
