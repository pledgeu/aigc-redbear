-- 在 fixture 之后执行，所有写入末尾回滚。断言失败立即停止。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL plpgsql.check_asserts=on;
DO $$ BEGIN
 IF current_database() !~ '^hsmm_lab_' OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
    IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.' THEN RAISE EXCEPTION 'Lab only'; END IF;
END $$;
CREATE FUNCTION pg_temp.reject(sql_text text,pattern text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE sql_text;
    EXCEPTION WHEN OTHERS THEN
        IF SQLERRM ~ pattern OR SQLSTATE=pattern THEN RETURN; END IF;
        RAISE;
    END;
    RAISE EXCEPTION 'Missing rejection for %',sql_text;
END $$;

-- 跨供应商拼接、纯文本、历史封版修改、非有限数值和未冻结出站必须失败。
SELECT pg_temp.reject($s$INSERT INTO routes(id,capability_id,provider_id,channel_id,provider_model_id) VALUES(5,1,2,1,2)$s$,'23503');
INSERT INTO capabilities(id,publication_id,version,family,operation,execution) VALUES(4,1,1,'multimodal','understand','stream');
INSERT INTO ports VALUES(4,'in','prompt','text',1,1),(4,'out','summary','text',1,1);
SELECT pg_temp.reject($s$UPDATE capabilities SET enabled=true WHERE id=4$s$,'mandatory media');
INSERT INTO ports VALUES(4,'in','scene','image',1,4),(4,'in','sound','audio',1,1),(4,'in','clip','video',1,1),
                       (4,'out','speech','audio',0,1);
UPDATE capabilities SET enabled=true WHERE id=4;
SELECT pg_temp.reject($s$DELETE FROM ports WHERE capability_id=4$s$,'Sealed profile');
SELECT pg_temp.reject($s$UPDATE rates SET unit_price=0 WHERE tariff_id=1$s$,'Sealed rate');
SELECT pg_temp.reject($s$SELECT 'NaN'::exact_amount$s$,'23514');
SELECT pg_temp.reject($s$INSERT INTO attempts(id,request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id)
                         VALUES(5,'10000000-0000-0000-0000-000000000002',1,1,1,1,2)$s$,'No active reservation');
SELECT pg_temp.reject($s$UPDATE channels SET endpoint='https://fake.invalid' WHERE id=1$s$,'new binding');
DO $$ BEGIN
    ASSERT pick_route(1)=1 AND pick_route(1,'{1}')=2;
    UPDATE channel_health SET state='open',probe_after=now()+interval '1 min' WHERE channel_id=1;
    ASSERT pick_route(1)=2;
    UPDATE channel_health SET state='healthy' WHERE channel_id=1;
END $$;

-- 验证别名、Key 白名单和并发上限。测试请求不会在外层事务之外可见。
INSERT INTO open_model_publications SELECT 2,'canonical',model_id,task_type,NULL,NULL,'Y','','{}','{}','{}',1,true,'{}',now(),now()
 FROM open_model_publications WHERE id=1;
INSERT INTO open_model_publication_versions VALUES(2,2,1,NULL,NULL,1,'{}',now());
INSERT INTO model_aliases VALUES ('external',1,true),('canonical',1,true);
INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,params,input_files,result_summary,
 pricing_snapshot,quoted_point,cost_point,dispatch_status,dispatch_attempts,submitted_at,created_at,updated_at)
 SELECT 7,'GT-aliased',1,1,task_type,'pending',0,params,input_files,result_summary,pricing_snapshot,20,0,'pending',0,now(),now(),now()
 FROM generate_tasks WHERE id=1;
INSERT INTO open_generations SELECT md5('alias')::uuid,application_id,key_id,7,'canonical',source,repeat('e',64),request_hash,snapshot,now()
 FROM open_generations WHERE task_id=1;
CREATE FUNCTION pg_temp.accept_alias() RETURNS void LANGUAGE sql AS $$
 INSERT INTO requests(id,generation_id,application_id,user_id,key_id,capability_id,sale_tariff_id,point_value_cny)
 SELECT id,id,application_id,1,key_id,1,1,.01 FROM open_generations WHERE task_id=7
$$;
SELECT pg_temp.reject('SELECT pg_temp.accept_alias()','Inconsistent GT');
UPDATE open_generations SET public_model='external' WHERE task_id=7;
INSERT INTO key_policies(budget_id,revision,mode) VALUES(md5('budget')::uuid,1,'invoke');
SELECT pg_temp.reject('SELECT pg_temp.accept_alias()','Key permission');
INSERT INTO key_models VALUES(md5('budget')::uuid,1);
INSERT INTO key_networks VALUES(md5('budget')::uuid,'2001:db8:1::/48');
SET LOCAL hs_mm.client_ip='192.0.2.1';
SELECT pg_temp.reject('SELECT pg_temp.accept_alias()','Key permission');
SET LOCAL hs_mm.client_ip='2001:db8:1::1234';
UPDATE key_policies SET concurrent_limit=3;
SELECT pg_temp.reject('SELECT pg_temp.accept_alias()','Family quota');
UPDATE key_policies SET concurrent_limit=4;
SELECT pg_temp.accept_alias();
DO $$
DECLARE k uuid:=md5('key')::uuid; app uuid:='00000000-0000-0000-0000-000000000001';
BEGIN
    UPDATE key_policies SET mode='read';
    ASSERT key_permits(k,app,1,'2001:db8:1::1',false);
    ASSERT NOT key_permits(k,app,1,'2001:db8:1::1',true);
    ASSERT NOT key_permits(k,app,2,'2001:db8:1::1',false);
    ASSERT NOT key_permits(k,app,1,'192.0.2.2',false);
    INSERT INTO key_validity VALUES(k,now()-interval '1 hour',now()-interval '2 hours');
    ASSERT NOT key_permits(k,app,1,'2001:db8:1::1',false);
    DELETE FROM key_validity WHERE key_id=k;
END $$;

-- 一次视频、音频混合输入，多模态输出，音频 token 缺回执拒收。
INSERT INTO tariffs(id,capability_id,side,currency,starts_at,multiplier,sealed) VALUES(4,4,'sale','CNY',now()-interval '1 day',1.5,true);
INSERT INTO requests(id,application_id,user_id,capability_id,sale_tariff_id,point_value_cny)
 VALUES(md5('mixed')::uuid,'00000000-0000-0000-0000-000000000001',1,4,4,.01);
INSERT INTO io_items SELECT created_at,id,n,capability_id,d,r,m FROM requests
 CROSS JOIN (VALUES(1,'in','scene','image'),(2,'in','clip','video'),(3,'in','sound','audio'),
 (4,'in','prompt','text'),(5,'out','summary','text'),(6,'out','speech','audio')) x(n,d,r,m)
 WHERE id=md5('mixed')::uuid;
INSERT INTO video_usage(accepted_at,request_id,item_no,duration_ms,width_px,height_px,resolution,frame_count)
 SELECT created_at,id,2,4042,640,640,'480p',97 FROM requests WHERE id=md5('mixed')::uuid;
INSERT INTO audio_usage(accepted_at,request_id,item_no,duration_ms,audio_tokens,receipt_ref)
 SELECT created_at,id,3,3050,105,'voice-usage' FROM requests WHERE id=md5('mixed')::uuid;
SELECT pg_temp.reject($s$INSERT INTO audio_usage(accepted_at,request_id,item_no,audio_tokens)
 SELECT created_at,id,6,110 FROM requests WHERE id=md5('mixed')::uuid$s$,'23514');
SELECT pg_temp.reject($s$INSERT INTO audio_usage(accepted_at,request_id,item_no,duration_ms)
 SELECT created_at,id,2,5000 FROM requests WHERE id=md5('mixed')::uuid$s$,'23503');
INSERT INTO audio_usage(accepted_at,request_id,item_no,duration_ms)
 SELECT created_at,id,6,5000 FROM requests WHERE id=md5('mixed')::uuid;

-- 计量、支付、退款和统计。用户售价 2 × 0.061 + 0.001 = 0.123 CNY，整单 13 分。采购 0.01 USD。
DO $$
DECLARE q requests; r reservations; k date;
BEGIN
    SELECT * INTO STRICT q FROM requests WHERE id='10000000-0000-0000-0000-000000000001';
    k:=q.created_at::date;
    ASSERT (SELECT (balance,frozen_balance)=(80::bigint,20::bigint) FROM user_point_accounts WHERE user_id=1);
    INSERT INTO http_logs(request_id,path_template,kind,outcome,http_status,elapsed_ms,first_ms)
        VALUES(q.id,'/api/open/v1/generations','submit','accepted',202,40,35),(q.id,'/api/open/v1/generations','submit','replayed',200,8,6);
    INSERT INTO io_items VALUES(q.created_at,q.id,1,1,'in','prompt','text'),(q.created_at,q.id,2,1,'out','result','image'),
                               (q.created_at,q.id,3,1,'out','result','image');
    INSERT INTO image_usage(accepted_at,request_id,item_no,width_px,height_px,quality)
        VALUES(q.created_at,q.id,2,1024,1024,'hd'),(q.created_at,q.id,3,1024,1024,'hd');
    UPDATE generate_tasks SET status='processing',started_at=clock_timestamp() WHERE id=1;
    PERFORM pg_temp.reject($s$INSERT INTO cost_receipts VALUES(1,'1/invoice/demo/1','CNY',.01,1)$s$,'Procurement currency');
    PERFORM pg_temp.reject($s$INSERT INTO cost_receipts VALUES(1,'2/invoice/demo/1','USD',.01,7)$s$,'Procurement currency');
    INSERT INTO cost_receipts VALUES(1,'1/invoice/demo/1','USD',.01,7);
    INSERT INTO bill_lines VALUES(q.created_at,q.id,1,1,2,'image.out','hd',2,'upstream','cost1'),
                                 (q.created_at,q.id,2,NULL,1,'image.out','hd',2,'platform','images');
    BEGIN
        INSERT INTO bill_lines VALUES(q.created_at,q.id,3,NULL,1,'api.calls','base',2,'platform','duplicate');
        PERFORM capture_request(q.id);
        RAISE EXCEPTION 'Wrong request count accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM <> 'Meter count inconsistent with request' THEN RAISE; END IF; END;
    PERFORM pg_temp.reject(format('SELECT capture_request(%L)',q.id),'Missing required sale meter');
    INSERT INTO bill_lines VALUES(q.created_at,q.id,3,NULL,1,'api.calls','base',1,'platform','gateway');
    SELECT * INTO STRICT r FROM capture_request(q.id);
    ASSERT r.state='captured' AND r.charged_points=13 AND r.calculated_points=13;
    PERFORM capture_request(q.id);
    ASSERT (SELECT (balance,frozen_balance)=(87::bigint,0::bigint) FROM user_point_accounts WHERE user_id=1);
    ASSERT (SELECT count(*)=2 FROM reservation_events WHERE request_id=q.id);
    ASSERT (SELECT known_cny=.07 AND net_points=13 AND missing_receipts=0 FROM request_report WHERE id=q.id);
    PERFORM refresh_day(k); PERFORM refresh_day(k);
    ASSERT (SELECT sum(net_points)=13 AND sum(request_count)=1 FROM daily_usage WHERE day_utc=k);
    PERFORM pg_temp.reject(format('INSERT INTO bill_lines VALUES(%L,%L,4,NULL,1,''api.calls'',''base'',1,''platform'',''retry'')',q.created_at,q.id),'Sale closed');
    PERFORM apply_wallet(q.id,'refund',NULL,'delivery_failure');
    PERFORM refresh_day(k);
    ASSERT (SELECT sum(net_points)=0 AND sum(request_count)=1 FROM daily_usage WHERE day_utc=k);
    ASSERT (SELECT (balance,frozen_balance)=(100::bigint,0::bigint) FROM user_point_accounts WHERE user_id=1);
END $$;

-- 月界裁剪及跨月伪造。相同逻辑请求不能在另一月重复记量。
SELECT prepare_month(date_trunc('month',now())::date);
SELECT pg_temp.reject($s$INSERT INTO io_items SELECT created_at+interval '1 month',id,7,4,'out','speech','audio'
 FROM requests WHERE id=md5('mixed')::uuid$s$,'23503');
DO $$ DECLARE plan json; BEGIN
 EXECUTE format('EXPLAIN (FORMAT JSON) SELECT * FROM image_usage WHERE accepted_at>=%L AND accepted_at<%L',
     date_trunc('month',now()),date_trunc('month',now())+interval '1 month') INTO plan;
 ASSERT (plan->0->'Plan'->>'Relation Name') IS NOT DISTINCT FROM 'image_usage_'||to_char(now(),'YYYYMM');
END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
