-- Disposable network-disabled restore only. Both API and worker transactions actually commit.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path=pg_catalog,hidata_common,pg_temp;
DO $$ BEGIN
 IF current_database()<>'hsmm_canary' OR current_setting('listen_addresses')<>'' OR inet_server_addr() IS NOT NULL
   OR session_user<>'rehearsal_owner' THEN RAISE EXCEPTION 'Offline restore only'; END IF;
END $$;
SELECT u.id AS who, k.id AS kid, a.id AS app FROM users u JOIN open_applications a ON a.owner_id=u.id
 JOIN open_api_keys k ON k.application_id=a.id WHERE starts_with(u.account,'hsverify_mm_')
 AND NOT k.active AND u.status=2 ORDER BY u.id DESC LIMIT 1 \gset
UPDATE users SET status=1 WHERE id=:who;
UPDATE open_api_keys SET active=true WHERE id=:'kid';
UPDATE user_point_accounts SET balance=100000,frozen_balance=0 WHERE user_id=:who;
CREATE TEMP TABLE sample AS
 SELECT row_number() OVER (ORDER BY c.id) AS n, p.model_id,p.active_version,coalesce(a.alias,p.public_id) AS name,
 p.task_type,gen_random_uuid() AS req, f.multiplier,c.operation,c.id AS cap
 FROM hs_mm.capabilities c JOIN open_model_publications p ON c.publication_id=p.id AND p.active_version=c.version
 JOIN hs_mm.tariffs f ON f.capability_id=c.id AND f.side='sale'
 LEFT JOIN hs_mm.model_aliases a ON a.publication_id=p.id AND a.enabled
 WHERE c.profile='native_tx_v1' AND c.enabled;
DO $$ BEGIN IF (SELECT count(DISTINCT model_id) FROM sample)<148 THEN RAISE EXCEPTION 'Catalog incomplete'; END IF; END $$;
INSERT INTO files(user_id,file_name,original_name,file_type,mime_type,file_ext,file_size,storage_type,storage_path,metadata,status,created_at)
 SELECT :who,'lab','lab',k,k||'/test','dat',100,'oss','test/'||gen_random_uuid(),'{}',1,now()
 FROM unnest(ARRAY['image','audio','video']) k;
ALTER TABLE sample ADD COLUMN input jsonb DEFAULT '[]'::jsonb;
UPDATE sample s SET input=jsonb_build_array(jsonb_build_object('id',f.id)) FROM files f
 WHERE f.user_id=:who AND f.file_name='lab' AND s.operation='understand_'||f.file_type;
GRANT SELECT ON sample TO hs_login_api,hs_login_worker;
SET LOCAL ROLE hs_login_api;
INSERT INTO generate_tasks(task_id,user_id,model_id,task_type,status,progress,params,input_files,result_summary,pricing_snapshot,
 quoted_point,cost_point,dispatch_status,dispatch_attempts,submitted_at,created_at,updated_at)
 SELECT 'GTtrial'||n,:who,model_id,task_type,'pending',0,'{}',input,'{}',jsonb_build_object(
 'policy',jsonb_build_object('point_value_cny','0.01'),'commercial',jsonb_build_object('sale',jsonb_build_object('multiplier',multiplier))),
 10,0,'pending',0,now(),now(),now() FROM sample;
INSERT INTO open_generations(id,application_id,key_id,task_id,public_model,source,idempotency_digest,request_hash,snapshot,created_at)
 SELECT s.req,:'app',:'kid',t.id,s.name,'api',encode(sha256(uuid_send(s.req)),'hex'),repeat('b',64),'{}',now()
 FROM sample s JOIN generate_tasks t ON t.task_id='GTtrial'||s.n;
UPDATE user_point_accounts SET balance=99990,frozen_balance=10*(SELECT count(*) FROM sample) WHERE user_id=:who;
INSERT INTO point_transactions(user_id,transaction_no,transaction_type,change_amount,balance_after,related_type,related_id,metadata,created_at)
 SELECT :who,'trial-cost'||s.n,'task_cost',-10,99990,'generate_task',t.id,'{"status":"frozen"}',now()
 FROM sample s JOIN generate_tasks t ON t.task_id='GTtrial'||s.n;
UPDATE open_generations g SET snapshot=jsonb_build_object('release','{}'::jsonb,'model_version',s.active_version,'native_max_points',10)
 FROM sample s WHERE g.id=s.req;
COMMIT;
BEGIN;
SET LOCAL search_path=pg_catalog,hidata_common,pg_temp;
DO $$ BEGIN
 IF (SELECT count(*) FROM sample)<>(SELECT count(*) FROM hs_mm.reservations w JOIN sample s ON s.req=w.request_id AND w.state='held')
 THEN RAISE EXCEPTION 'Missing hold'; END IF;
END $$;
SET CONSTRAINTS ALL DEFERRED;
SET LOCAL ROLE hs_login_worker;
UPDATE generate_tasks t SET status=CASE WHEN s.n%3=0 THEN 'failed' ELSE 'success' END,
 cost_point=CASE s.n%3 WHEN 0 THEN 0 WHEN 1 THEN 7 ELSE 10 END FROM sample s WHERE t.task_id='GTtrial'||s.n;
INSERT INTO point_transactions(user_id,transaction_no,transaction_type,change_amount,balance_after,related_type,related_id,metadata,created_at)
 SELECT :who,'trial-end'||s.n,CASE WHEN s.n%3=0 THEN 'task_refund' ELSE 'task_adjustment' END,10-t.cost_point,99995,'generate_task',t.id,'{}',now()
 FROM sample s JOIN generate_tasks t ON t.task_id='GTtrial'||s.n WHERE s.n%3<>2;
UPDATE user_point_accounts SET frozen_balance=0 WHERE user_id=:who;
COMMIT;
BEGIN READ ONLY;
DO $$ BEGIN
 IF (SELECT count(*)*2 FROM sample)<>(SELECT count(*) FROM hs_mm.reservation_events e JOIN sample s ON s.req=e.request_id)
 OR EXISTS(SELECT FROM hs_mm.reservations w JOIN sample s ON s.req=w.request_id WHERE w.state='held')
 THEN RAISE EXCEPTION 'Missing settlement'; END IF;
END $$;
SELECT 'covered profiles',count(*),count(DISTINCT model_id) FROM sample;
DO $$ BEGIN
 IF EXISTS(SELECT FROM sample s JOIN hs_mm.requests q ON q.id=s.req JOIN hidata_common.open_generations g ON g.id=q.id
    WHERE hs_mm.rollout_writer(q.capability_id,q.user_id,q.application_id,q.key_id,g.idempotency_digest)<>'replay_legacy')
 THEN RAISE EXCEPTION 'Unexpected rollout'; END IF;
END $$;
ROLLBACK;
