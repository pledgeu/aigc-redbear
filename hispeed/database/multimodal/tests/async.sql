-- 仅隔离实验库。依赖 tests/fixture.sql。所有样例回滚，序列允许自然跳号。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
DO $$
DECLARE
    alpha uuid:='00000000-0000-0000-0000-000000000001';
    beta uuid:='00000000-0000-0000-0000-000000000002';
    one_req uuid:='10000000-0000-0000-0000-000000000001';
    two_req uuid:='10000000-0000-0000-0000-000000000002';
    delivery uuid:=gen_random_uuid(); lease uuid:=gen_random_uuid(); config bigint;
    claimed record; stale uuid; current_try bigint;
BEGIN
    IF current_database() !~ '^hsmm_lab_[a-z0-9_]+$' OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
       IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.' THEN RAISE EXCEPTION 'Lab only'; END IF;

    INSERT INTO files(id,user_id,file_name,file_type,mime_type,file_size,storage_type,storage_path,metadata,status,created_at)
    SELECT i,1,'demo.png','image','image/png',40,'oss','private/'||i,'{}',1,now() FROM generate_series(51,54) i;
    INSERT INTO open_application_files VALUES (51,alpha,now()),(52,beta,now()),(53,alpha,now());
    BEGIN
        INSERT INTO file_policies(file_id,application_id) VALUES(52,alpha);
        RAISE EXCEPTION 'Another application gained ownership';
    EXCEPTION WHEN check_violation THEN NULL; END;
    INSERT INTO file_policies(file_id,application_id,access_mode,state)
    VALUES(51,alpha,'application','ready'),(52,beta,'application','ready'),(53,alpha,'owner','ready');
    INSERT INTO request_files VALUES(two_req,'in','reference',1,51);
    BEGIN
        INSERT INTO request_files VALUES(two_req,'in','reference',2,52);
        RAISE EXCEPTION 'Cross-application reference accepted';
    EXCEPTION WHEN check_violation THEN NULL; END;
    BEGIN
        INSERT INTO request_files VALUES(two_req,'in','reference',2,53);
        RAISE EXCEPTION 'API key read owner-only media';
    EXCEPTION WHEN check_violation THEN NULL; END;
    BEGIN
        INSERT INTO request_files VALUES(two_req,'in','reference',5,51);
        RAISE EXCEPTION 'Exceeded port maximum';
    EXCEPTION WHEN check_violation THEN NULL; END;
    UPDATE file_policies SET expires_at=now()-interval '1 minute' WHERE file_id=51;
    BEGIN
        INSERT INTO request_files VALUES(two_req,'in','reference',2,51);
        RAISE EXCEPTION 'Expired input accepted';
    EXCEPTION WHEN check_violation THEN NULL; END;
    BEGIN
        INSERT INTO task_control(task_id,deadline_at) VALUES(3,now()+interval '1 hour');
        RAISE EXCEPTION 'Claim possible without wallet';
    EXCEPTION WHEN foreign_key_violation THEN NULL; END;

    PERFORM apply_wallet(two_req,'hold');
    INSERT INTO task_control(task_id,deadline_at) VALUES(2,now()+interval '30 minutes');
    SELECT * INTO STRICT claimed FROM claim_task(2,1);
    IF claimed.work<>'submit' OR claimed.upstream_key IS NULL OR EXISTS(SELECT FROM claim_task(2,1))
       THEN RAISE EXCEPTION 'Duplicate or invalid initial claim'; END IF;
    UPDATE attempts SET state='rejected',error_code='busy',finished_at=clock_timestamp() WHERE id=claimed.selected_attempt;
    PERFORM finish_task_step(2,claimed.token,'submit',0,'busy');
    SELECT * INTO STRICT claimed FROM claim_task(2,2);
    IF claimed.work<>'submit' OR (SELECT channel_id FROM attempts WHERE id=claimed.selected_attempt)<>2 THEN
        RAISE EXCEPTION 'Confirmed rejection did not permit alternate'; END IF;
    stale:=claimed.token; current_try:=claimed.selected_attempt;
    UPDATE attempts SET state='unknown' WHERE id=current_try;
    BEGIN
        PERFORM finish_task_step(2,stale,'submit',0,'timeout');
        RAISE EXCEPTION 'Uncertain submission was retried';
    EXCEPTION WHEN check_violation THEN NULL; END;
    -- 模拟当前执行者失联。新执行者只能核查同一作业。
    UPDATE task_control SET lease_until=clock_timestamp()-interval '1 second' WHERE task_id=2;
    SELECT * INTO STRICT claimed FROM claim_task(2,1);
    IF claimed.work<>'reconcile' OR claimed.selected_attempt<>current_try OR claimed.token=stale
       THEN RAISE EXCEPTION 'Recovery must reconcile the previous attempt'; END IF;
    BEGIN
        PERFORM finish_task_step(2,stale,'review');
        RAISE EXCEPTION 'Stale lease was accepted';
    EXCEPTION WHEN check_violation THEN NULL; END;
    BEGIN
        PERFORM finish_task_step(2,claimed.token,'done');
        RAISE EXCEPTION 'Closed task with held balance';
    EXCEPTION WHEN check_violation THEN NULL; END;

    INSERT INTO callback_inbox(channel_id,upstream_id,event_id,event_type,body_digest)
        VALUES(2,'remote-2','e1','succeeded',sha256('ok'::bytea));
    INSERT INTO callback_inbox(channel_id,upstream_id,event_id,event_type,body_digest)
        VALUES(2,'remote-2','e1','succeeded',sha256('ok'::bytea)) ON CONFLICT DO NOTHING;
    IF FOUND THEN RAISE EXCEPTION 'Duplicate callback accepted'; END IF;
    BEGIN
        UPDATE callback_inbox SET attempt_id=1 WHERE channel_id=2;
        RAISE EXCEPTION 'Wrong upstream attempt accepted';
    EXCEPTION WHEN check_violation THEN NULL; END;
    UPDATE attempts SET state='accepted',upstream_id='remote-2' WHERE id=current_try;
    PERFORM finish_task_step(2,claimed.token,'poll');
    SELECT * INTO STRICT claimed FROM claim_task(2);
    IF claimed.work<>'poll' THEN RAISE EXCEPTION 'Expected poll'; END IF;
    UPDATE attempts SET state='succeeded',finished_at=clock_timestamp() WHERE id=current_try;
    UPDATE callback_inbox SET attempt_id=current_try,state='applied',processed_at=clock_timestamp() WHERE channel_id=2;
    INSERT INTO callback_inbox(channel_id,upstream_id,event_id,event_type,body_digest,attempt_id)
        VALUES(2,'remote-2','e2','succeeded',sha256('ok'::bytea),current_try);
    BEGIN
        UPDATE callback_inbox SET state='applied',processed_at=clock_timestamp() WHERE channel_id=2 AND event_id='e2';
        RAISE EXCEPTION 'Two terminal callbacks applied';
    EXCEPTION WHEN unique_violation THEN NULL; END;
    PERFORM finish_task_step(2,claimed.token,'store');
    SELECT * INTO STRICT claimed FROM claim_task(2);
    IF claimed.work<>'store' THEN RAISE EXCEPTION 'Expected materialization'; END IF;

    INSERT INTO generate_task_outputs(generation_task_pk,user_id,output_type,file_id,metadata,sort_order,created_at)
        VALUES(2,1,'image',54,'{}',0,now());
    BEGIN
        INSERT INTO file_policies(file_id,application_id,origin_generation_id,state) VALUES(54,alpha,two_req,'ready');
        RAISE EXCEPTION 'An incomplete result became accessible';
    EXCEPTION WHEN check_violation THEN NULL; END;
    UPDATE generate_tasks SET status='processing' WHERE id=2;
    INSERT INTO io_items(accepted_at,request_id,item_no,capability_id,direction,role,modality)
    SELECT r.created_at,r.id,x.n,r.capability_id,x.d,x.role,x.media
      FROM requests r CROSS JOIN (VALUES (1,'in','prompt','text'),(2,'in','reference','image'),
                                         (3,'out','result','image')) x(n,d,role,media)
     WHERE r.id=two_req;
    INSERT INTO image_usage(accepted_at,request_id,item_no,width_px,height_px,quality)
    SELECT r.created_at,r.id,x.n,x.w,x.h,x.quality
      FROM requests r CROSS JOIN (VALUES (2,512,512,'standard'),(3,1024,1024,'hd')) x(n,w,h,quality)
     WHERE r.id=two_req;
    INSERT INTO bill_lines(accepted_at,request_id,line_no,tariff_id,meter,variant,quantity,source,evidence_ref)
    SELECT r.created_at,r.id,x.n,1,x.m,x.v,1,'platform','test-measurement'
    FROM requests r CROSS JOIN (VALUES (1,'image.out','hd'),(2,'api.calls','base')) x(n,m,v) WHERE r.id=two_req;
    PERFORM capture_request(two_req);
    INSERT INTO file_policies(file_id,application_id,origin_generation_id,state,access_mode)
        VALUES(54,alpha,two_req,'ready','application');
    INSERT INTO request_files VALUES(two_req,'out','result',1,54),(one_req,'in','reference',1,54);
    BEGIN
        INSERT INTO request_files VALUES(one_req,'out','result',1,54);
        RAISE EXCEPTION 'Output attributed to an unrelated task';
    EXCEPTION WHEN check_violation THEN NULL; END;
    PERFORM finish_task_step(2,claimed.token,'done');
    IF EXISTS(SELECT FROM claim_task(2,1)) OR (SELECT count(*) FROM attempts WHERE request_id=two_req)<>2
       OR (SELECT charged_points FROM reservations WHERE request_id=two_req)<>7
       THEN RAISE EXCEPTION 'Task or settlement replay'; END IF;

    INSERT INTO open_webhook_configs(application_id,version,url,enabled,encrypted_key,updated_at)
      VALUES(alpha,1,'https://example.invalid/test',true,'fixture',now()) RETURNING id INTO config;
    INSERT INTO open_webhook_deliveries(id,generation_id,config_id,status,event_type,payload,attempts,
        cycle_attempts,manual_retries,lease_token,lease_until,last_error,created_at)
        VALUES(delivery,two_req,config,'delivering','generation.succeeded','{}',1,1,0,lease,now()+interval '1 minute','',now());
    BEGIN
        INSERT INTO delivery_attempts(lease_token,delivery_id,event_type,attempt_no)
            VALUES(gen_random_uuid(),delivery,'generation.succeeded',1);
        RAISE EXCEPTION 'Invalid delivery lease accepted';
    EXCEPTION WHEN check_violation THEN NULL; END;
    INSERT INTO delivery_attempts(lease_token,delivery_id,event_type,attempt_no)
        VALUES(lease,delivery,'generation.succeeded',1);
    UPDATE delivery_attempts SET finished_at=clock_timestamp(),http_status=204 WHERE lease_token=lease;
    BEGIN
        UPDATE delivery_attempts SET http_status=201 WHERE lease_token=lease;
        RAISE EXCEPTION 'Acknowledgement was overwritten';
    EXCEPTION WHEN check_violation THEN NULL; END;
    lease:=gen_random_uuid();
    UPDATE open_generations SET snapshot=jsonb_build_object('_seedance_callback',jsonb_build_object(
        'lease',replace(lease::text,'-',''),'due',extract(epoch FROM clock_timestamp())::bigint+60,'attempt',1))
        WHERE id=two_req;
    INSERT INTO delivery_attempts(lease_token,generation_id,event_type,attempt_no) VALUES(lease,two_req,'succeeded',1);
    UPDATE delivery_attempts SET finished_at=clock_timestamp(),error_code='network_timeout' WHERE lease_token=lease;
    -- 截止时间已过，GT 1 已有上游成功凭据，禁止重提或释放预留。
    INSERT INTO task_control(task_id,next_run_at,deadline_at) VALUES(1,now()-interval '2 minutes',now()-interval '1 minute');
    PERFORM claim_task(1,1);
    IF (SELECT step FROM task_control WHERE task_id=1)<>'review'
       OR (SELECT state FROM reservations WHERE request_id=one_req)<>'held'
       OR (SELECT count(*) FROM attempts WHERE request_id=one_req)<>1 THEN RAISE EXCEPTION 'Expired task changed funds'; END IF;
END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
