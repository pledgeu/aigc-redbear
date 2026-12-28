-- P2 | 独立站 v1。仅安装扩展，原上传、GT、应用 Webhook 和逐任务回调仍由原服务写入。
BEGIN;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
DO $$
BEGIN
    IF current_setting('server_version_num')::int < 160000
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR to_regclass('hs_mm.requests') IS NULL OR to_regclass('hs_mm.attempts') IS NULL
       OR to_regclass('hs_mm.reservations') IS NULL OR to_regprocedure('hs_mm.capture_request(uuid)') IS NULL
    THEN RAISE EXCEPTION 'Requires standalone v1 and hs_mm P0/P1'; END IF;
END $$;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;

-- 复用 files 的用户、对象键、格式、字节数及媒体元数据。软删除保留引用。
-- 若日后按原站流程物理删除文件，仅随文件清除扩展行，不反向删除任何旧记录。
CREATE TABLE file_policies (
    file_id bigint PRIMARY KEY REFERENCES files ON DELETE CASCADE, -- 原文件元数据，一文件一策略
    application_id uuid NOT NULL REFERENCES open_applications, -- 文件授权边界
    origin_generation_id uuid REFERENCES open_generations, -- 成功产出的来源受理号，上传文件留空
    access_mode text NOT NULL DEFAULT 'owner' CHECK(access_mode IN ('owner','application')), -- 仅本人控制台或允许所属应用调用
    state text NOT NULL DEFAULT 'checking' CHECK(state IN ('checking','ready','quarantined','deleting','deleted')), -- 校验、可用、隔离、清理中或已清理
    object_version text CHECK(btrim(object_version)<>''), -- 启用对象版本管理时固定的版本号
    expires_at timestamptz CHECK(isfinite(expires_at)), -- 停止新访问的绝对时间，空表示无自动过期
    deleted_at timestamptz CHECK(isfinite(deleted_at)), -- 对象存储确认删除时间
    created_at timestamptz NOT NULL DEFAULT now(), -- 策略创建时间
    CHECK((state='deleted')=(deleted_at IS NOT NULL) AND (deleted_at IS NULL OR deleted_at>=created_at))
);
CREATE INDEX files_by_app ON file_policies(application_id,created_at DESC,file_id DESC);
CREATE INDEX files_by_origin ON file_policies(origin_generation_id) WHERE origin_generation_id IS NOT NULL;
CREATE INDEX files_expiry ON file_policies(expires_at,file_id) WHERE expires_at IS NOT NULL AND state<>'deleted';
CREATE TABLE request_files (
    request_id uuid REFERENCES requests, -- 已受理的请求号
    direction text CHECK(direction IN ('in','out')), -- 输入或产出
    role text CHECK(role<>''), -- 对应该请求发布能力的语义槽位
    ordinal integer CHECK(ordinal>0), -- 同一槽位内从 1 开始的文件顺序
    file_id bigint NOT NULL REFERENCES file_policies ON DELETE CASCADE, -- 已校验应用归属的文件
    PRIMARY KEY(request_id,direction,role,ordinal)
);
CREATE INDEX requests_by_file ON request_files(file_id,request_id);

-- 对应 open_platform_files.require_app_files 的两条授权路径。每次绑定都再查原归属。
-- 列表、签名下载及复用成功产出时，服务仍须重检当前密钥的应用和模型可见范围。
CREATE FUNCTION check_media_owner(p_file bigint,p_app uuid,p_origin uuid)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE owner bigint; media text;
BEGIN
    SELECT f.user_id,f.file_type INTO owner,media
    FROM files f JOIN open_applications a ON a.owner_id=f.user_id AND a.id=p_app
    WHERE f.id=p_file AND f.status=1 AND f.file_type IN ('image','audio','video')
    FOR SHARE OF f,a;
    IF NOT FOUND THEN RAISE EXCEPTION 'Inactive or unowned media' USING ERRCODE='23514'; END IF;
    IF p_origin IS NULL THEN
        PERFORM FROM open_application_files WHERE file_id=p_file AND application_id=p_app FOR SHARE;
    ELSE
        PERFORM FROM open_generations g JOIN generate_tasks t ON t.id=g.task_id
        JOIN generate_task_outputs o ON o.generation_task_pk=t.id
        WHERE g.id=p_origin AND g.application_id=p_app AND t.user_id=owner AND t.status='success'
          AND o.user_id=owner AND o.file_id=p_file AND o.output_type=media FOR SHARE OF g,t,o;
    END IF;
    IF NOT FOUND THEN RAISE EXCEPTION 'No matching upload or successful output' USING ERRCODE='23514'; END IF;
END $$;
CREATE FUNCTION check_file_policy() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
BEGIN
    IF TG_OP='UPDATE' AND (OLD.state='deleted' OR (OLD.state='deleting' AND NEW.state<>'deleted')) THEN
        RAISE EXCEPTION 'Cannot reactivate an object pending deletion' USING ERRCODE='23514';
    END IF;
    IF TG_OP='INSERT' OR NEW.state='ready' THEN
        PERFORM check_media_owner(NEW.file_id,NEW.application_id,NEW.origin_generation_id);
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER file_identity BEFORE UPDATE ON file_policies
FOR EACH ROW EXECUTE FUNCTION guard_binding('access_mode','state','expires_at','deleted_at');
CREATE TRIGGER file_owner BEFORE INSERT OR UPDATE ON file_policies
FOR EACH ROW EXECUTE FUNCTION check_file_policy();

CREATE FUNCTION check_request_file() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE policy file_policies;
BEGIN
    SELECT p.* INTO policy FROM requests r
    JOIN open_generations g ON g.id=r.generation_id AND g.application_id=r.application_id
    JOIN file_policies p ON p.application_id=r.application_id AND p.file_id=NEW.file_id
    JOIN files f ON f.id=p.file_id AND f.user_id=r.user_id
    JOIN ports s ON s.capability_id=r.capability_id AND s.direction=NEW.direction AND s.role=NEW.role
    WHERE r.id=NEW.request_id AND s.modality=f.file_type AND NEW.ordinal<=s.max_count
      AND p.state='ready' AND (p.expires_at IS NULL OR p.expires_at>clock_timestamp())
      AND (p.access_mode='application' OR (r.key_id IS NULL AND g.source='playground'))
      AND (NEW.direction='in' OR p.origin_generation_id=r.generation_id)
    FOR SHARE OF p;
    IF NOT FOUND THEN RAISE EXCEPTION 'File outside request scope or port limits' USING ERRCODE='23514'; END IF;
    PERFORM check_media_owner(policy.file_id,policy.application_id,policy.origin_generation_id);
    RETURN NEW;
END $$;
CREATE TRIGGER request_file_scope BEFORE INSERT ON request_files FOR EACH ROW EXECUTE FUNCTION check_request_file();
CREATE TRIGGER request_file_lock BEFORE UPDATE ON request_files FOR EACH ROW EXECUTE FUNCTION immutable_row();

-- 仅接收在应用层校验签名和时钟后的事件。回调早于提交应答时暂不关联尝试。
-- 同一业务事件重发时比较规范化摘要。摘要不同须告警，不覆盖原记录。
CREATE TABLE callback_inbox (
    channel_id bigint REFERENCES channels, -- 验签使用的渠道修订
    upstream_id varchar(255) CHECK(btrim(upstream_id)<>''), -- 供应商作业号
    event_id varchar(255) CHECK(btrim(event_id)<>''), -- 作业内稳定事件号，缺失时用规范化事件摘要
    attempt_id bigint, -- 核实渠道与上游作业号后绑定的尝试
    event_type text NOT NULL CHECK(event_type IN ('progress','succeeded','failed','cancelled')), -- 适配器规范化的通知种类
    body_digest bytea NOT NULL CHECK(octet_length(body_digest)=32), -- 核心业务载荷的 SHA-256 摘要
    evidence_key text CHECK(evidence_key !~ '://|[?#]' AND btrim(evidence_key)<>''), -- 不可回查时的私有加密回执对象键
    state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','applied','ignored','review')), -- 等待匹配、已处理、忽略或人工核查
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(), -- 验签接收时间
    processed_at timestamptz, -- 处理或转人工时间
    PRIMARY KEY(channel_id,upstream_id,event_id),
    FOREIGN KEY(attempt_id,channel_id) REFERENCES attempts(id,channel_id),
    CHECK((state='pending')=(processed_at IS NULL) AND processed_at>=received_at),
    CHECK(state<>'applied' OR attempt_id IS NOT NULL)
);
CREATE UNIQUE INDEX callback_terminal ON callback_inbox(attempt_id) WHERE state='applied' AND event_type<>'progress';
CREATE INDEX callback_pending ON callback_inbox(received_at) WHERE state='pending';
CREATE INDEX callback_history ON callback_inbox(attempt_id,received_at) WHERE attempt_id IS NOT NULL;
CREATE FUNCTION check_callback() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,pg_temp AS $$
DECLARE current_state text;
BEGIN
    IF (TG_OP='INSERT' AND NEW.state<>'pending') OR (TG_OP='UPDATE' AND
       (OLD.state IN ('applied','ignored') OR (OLD.attempt_id IS NOT NULL AND OLD.attempt_id IS DISTINCT FROM NEW.attempt_id))) THEN
        RAISE EXCEPTION 'Callback identity or state conflict' USING ERRCODE='23514';
    END IF;
    IF NEW.attempt_id IS NOT NULL THEN
        SELECT state INTO current_state FROM attempts
        WHERE id=NEW.attempt_id AND channel_id=NEW.channel_id AND upstream_id=NEW.upstream_id FOR SHARE;
        IF NOT FOUND OR (NEW.state='applied' AND current_state<>(CASE NEW.event_type
            WHEN 'progress' THEN 'accepted' WHEN 'succeeded' THEN 'succeeded' ELSE 'failed' END)) THEN
            RAISE EXCEPTION 'Mismatched supplier job or outcome' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER callback_identity BEFORE UPDATE ON callback_inbox
FOR EACH ROW EXECUTE FUNCTION guard_binding('state','attempt_id','processed_at');
CREATE TRIGGER callback_gate BEFORE INSERT OR UPDATE ON callback_inbox FOR EACH ROW EXECUTE FUNCTION check_callback();

-- 每次外发先随既有租约写一行，网络调用在提交后执行。中断结果未知时记录 worker_interrupted。
-- 应用通知以 delivery_id 为事件号。逐任务通知沿用 open_generations.snapshot 的独立租约。
CREATE TABLE delivery_attempts (
    lease_token uuid PRIMARY KEY, -- 本次外发领取的唯一执行令牌
    delivery_id uuid REFERENCES open_webhook_deliveries, -- 应用 Webhook 事件号
    generation_id uuid REFERENCES open_generations, -- 逐任务回调所属受理号，与应用事件二选一
    event_type varchar(64) NOT NULL CHECK(btrim(event_type)<>''), -- 通知事件或逐任务状态
    attempt_no integer NOT NULL CHECK(attempt_no>0), -- 应用事件累计尝试号或逐任务同状态尝试号
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(), -- 本次投递开始时间
    finished_at timestamptz, -- 投递结束或失联确认时间
    http_status smallint CHECK(http_status BETWEEN 100 AND 599), -- 客户端返回的 HTTP 状态码
    error_code varchar(64) CHECK(error_code ~ '^[a-z][a-z0-9_]*$'), -- 网络、签名、HTTP 或执行中断错误
    CHECK(num_nonnulls(delivery_id,generation_id)=1),
    CHECK(finished_at>=started_at),
    CHECK(CASE WHEN finished_at IS NULL THEN http_status IS NULL AND error_code IS NULL
               ELSE (error_code IS NULL)=coalesce(http_status BETWEEN 200 AND 299,false) END)
);
CREATE UNIQUE INDEX webhook_attempt_no ON delivery_attempts(delivery_id,attempt_no) WHERE delivery_id IS NOT NULL;
CREATE UNIQUE INDEX task_callback_no ON delivery_attempts(generation_id,event_type,attempt_no) WHERE generation_id IS NOT NULL;
CREATE INDEX delivery_unfinished ON delivery_attempts(started_at) WHERE finished_at IS NULL;
CREATE FUNCTION check_delivery_attempt() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
BEGIN
    IF TG_OP='UPDATE' THEN
        IF OLD.finished_at IS NOT NULL OR NEW.finished_at IS NULL THEN
            RAISE EXCEPTION 'Only one acknowledgement per attempt' USING ERRCODE='23514';
        END IF;
        -- 迟到的响应仅成为本次尝试的历史证据。旧事件的更新仍须按有效 lease_token 比较并交换。
        RETURN NEW;
    END IF;
    IF NEW.delivery_id IS NOT NULL THEN
        PERFORM FROM open_webhook_deliveries d JOIN open_webhook_configs c ON c.id=d.config_id
        JOIN open_generations g ON g.id=d.generation_id AND g.application_id=c.application_id
        JOIN open_applications a ON a.id=g.application_id JOIN generate_tasks t ON t.id=g.task_id AND t.user_id=a.owner_id
        WHERE d.id=NEW.delivery_id AND c.enabled AND d.status='delivering' AND d.lease_token=NEW.lease_token
          AND d.lease_until>clock_timestamp() AND d.attempts=NEW.attempt_no AND d.event_type=NEW.event_type FOR SHARE OF d;
    ELSE
        PERFORM FROM open_generations g
        WHERE g.id=NEW.generation_id AND (g.snapshot #>> '{_seedance_callback,lease}')::uuid=NEW.lease_token
          AND (g.snapshot #>> '{_seedance_callback,due}')::bigint>extract(epoch FROM clock_timestamp())
          AND greatest(1,(g.snapshot #>> '{_seedance_callback,attempt}')::int)=NEW.attempt_no FOR SHARE;
    END IF;
    IF NOT FOUND OR NEW.finished_at IS NOT NULL THEN
        RAISE EXCEPTION 'No matching outbound lease' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_identity BEFORE UPDATE ON delivery_attempts
FOR EACH ROW EXECUTE FUNCTION guard_binding('finished_at','http_status','error_code');
CREATE TRIGGER delivery_gate BEFORE INSERT OR UPDATE ON delivery_attempts FOR EACH ROW EXECUTE FUNCTION check_delivery_attempt();

-- 旧 GT 继续拥有业务状态、进度、投递次数和结果。此表仅负责执行权。
-- 激活新调度时必须将这些 GT 从旧 Celery 重投路径分流，禁止两个调度器共管。
CREATE TABLE task_control (
    task_id bigint PRIMARY KEY REFERENCES generate_tasks, -- 生成任务内部主键，必须有同一任务的预留
    step text NOT NULL DEFAULT 'submit' CHECK(step IN ('submit','poll','reconcile','store','review','done')), -- 下一步，复核与完成不自动领取
    retry_count integer NOT NULL DEFAULT 0 CHECK(retry_count>=0), -- 累计异常重试数，正常轮询不计
    max_retries integer NOT NULL DEFAULT 3 CHECK(max_retries>=0), -- 可自动重试的次数上限
    next_run_at timestamptz DEFAULT clock_timestamp(), -- 无租约的待执行时间
    deadline_at timestamptz NOT NULL CHECK(isfinite(deadline_at)), -- 超时转核查，禁止据此解冻
    lease_token uuid, -- 当前执行权凭证，过期或回写后失效
    lease_until timestamptz, -- 本次租约截止时间
    last_error varchar(64) CHECK(last_error ~ '^[a-z][a-z0-9_]*$'), -- 上次异常的安全分类
    FOREIGN KEY(task_id) REFERENCES reservations(task_id),
    CHECK(retry_count<=max_retries),
    CHECK((lease_token IS NULL)=(lease_until IS NULL)),
    CHECK(lease_until<=deadline_at AND next_run_at<=deadline_at),
    CHECK(num_nonnulls(next_run_at,lease_token)=CASE WHEN step IN ('review','done') THEN 0 ELSE 1 END)
);
CREATE INDEX task_due ON task_control(next_run_at,task_id) WHERE next_run_at IS NOT NULL;
CREATE INDEX task_expired ON task_control(lease_until,task_id) WHERE lease_until IS NOT NULL;
CREATE INDEX task_review ON task_control(deadline_at,task_id) WHERE step='review';
CREATE TRIGGER control_identity BEFORE UPDATE ON task_control FOR EACH ROW
EXECUTE FUNCTION guard_binding('step','retry_count','next_run_at','lease_token','lease_until','last_error');

-- 每次先取 GT 锁，与钱包使用相同顺序。先提交本事务，再按返回的 work 执行网络 I/O。
-- 仅 submit 允许发起新请求。提交意图与租约同事务，租约丢失后优先查单。
CREATE FUNCTION claim_task(p_task bigint,p_route bigint DEFAULT NULL,p_ttl_seconds integer DEFAULT 60)
RETURNS TABLE(work text,token uuid,selected_attempt bigint,upstream_key uuid)
LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE
    gt generate_tasks; ctrl task_control; hold reservations; last_try attempts; stamp timestamptz;
BEGIN
    IF p_ttl_seconds IS NULL OR p_ttl_seconds<=0 THEN RAISE EXCEPTION 'Invalid lease duration'; END IF;
    SELECT * INTO gt FROM generate_tasks WHERE id=p_task FOR NO KEY UPDATE SKIP LOCKED;
    IF NOT FOUND THEN RETURN; END IF;
    stamp:=clock_timestamp();
    SELECT * INTO ctrl FROM task_control WHERE task_id=p_task
        AND (next_run_at<=stamp OR lease_until<=stamp) FOR UPDATE SKIP LOCKED;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT * INTO STRICT hold FROM reservations WHERE task_id=p_task FOR SHARE;
    IF hold.state<>'held' OR gt.status NOT IN ('pending','processing') OR stamp>=ctrl.deadline_at
       OR (ctrl.lease_token IS NOT NULL AND ctrl.retry_count>=ctrl.max_retries) THEN
        UPDATE task_control SET step=CASE WHEN (hold.state='captured' AND gt.status='success')
                                         OR (hold.state='refunded' AND gt.status='failed')
                                         OR (hold.state='released' AND gt.status IN ('failed','cancelled'))
                                         THEN 'done' ELSE 'review' END,
               next_run_at=NULL,lease_token=NULL,lease_until=NULL,
               last_error=CASE WHEN stamp>=deadline_at THEN 'deadline' ELSE 'stopped' END
         WHERE task_id=p_task;
        RETURN;
    END IF;
    SELECT * INTO last_try FROM attempts WHERE request_id=hold.request_id ORDER BY attempt_no DESC LIMIT 1;
    work:=ctrl.step;
    IF work='submit' AND (gt.provider_task_id IS NOT NULL
       OR gt.result_summary #>> '{_provider_job,phase}' IN ('submitting','unknown','accepted','completed')
       OR EXISTS(SELECT FROM attempts WHERE request_id=hold.request_id AND state<>'rejected')) THEN
        work:='reconcile';
    END IF;
    IF work='submit' THEN
        IF p_route IS NULL THEN RAISE EXCEPTION 'Route required for a new submission'; END IF;
        INSERT INTO attempts AS a(request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id,started_at)
        SELECT hold.request_id,coalesce(last_try.attempt_no,0)+1,r.capability_id,r.id,r.channel_id,
               select_tariff(r.capability_id,stamp,NULL,r.id),stamp
          FROM routes r WHERE r.id=p_route
        RETURNING a.* INTO STRICT last_try;
    END IF;
    token:=gen_random_uuid();
    selected_attempt:=last_try.id;
    upstream_key:=last_try.submit_key;
    UPDATE task_control SET step=CASE WHEN work='submit' THEN 'reconcile' ELSE work END,
           retry_count=retry_count+(lease_token IS NOT NULL)::int,
           last_error=CASE WHEN lease_token IS NOT NULL THEN 'lease_lost' ELSE last_error END,
           next_run_at=NULL,lease_token=token,lease_until=least(stamp+make_interval(secs=>p_ttl_seconds),deadline_at)
     WHERE task_id=p_task;
    RETURN NEXT;
END $$;

-- 同一短事务内写尝试结果、必要时结算、最后核销令牌。过期令牌抛错，整笔回滚。
CREATE FUNCTION finish_task_step(p_task bigint,p_token uuid,p_next text,p_delay_seconds integer DEFAULT 0,
                                 p_error text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE gt generate_tasks; ctrl task_control; hold reservations; stamp timestamptz;
BEGIN
    SELECT * INTO STRICT gt FROM generate_tasks WHERE id=p_task FOR NO KEY UPDATE;
    SELECT * INTO STRICT ctrl FROM task_control WHERE task_id=p_task FOR UPDATE;
    SELECT * INTO STRICT hold FROM reservations WHERE task_id=p_task FOR SHARE;
    stamp:=clock_timestamp();
    IF p_token IS NULL OR p_token IS DISTINCT FROM ctrl.lease_token OR ctrl.lease_until<=stamp
       OR p_next IS NULL OR p_delay_seconds IS NULL OR p_delay_seconds<0 THEN
        RAISE EXCEPTION 'Stale lease or invalid retry' USING ERRCODE='23514';
    END IF;
    IF p_next='done' THEN
        IF NOT ((gt.status='success' AND hold.state='captured')
               OR (gt.status='failed' AND hold.state='refunded')
               OR (gt.status IN ('failed','cancelled') AND hold.state='released')) THEN
            RAISE EXCEPTION 'GT or wallet not final' USING ERRCODE='23514';
        END IF;
    ELSIF hold.state<>'held' OR gt.status NOT IN ('pending','processing') THEN
        RAISE EXCEPTION 'Task is no longer active' USING ERRCODE='23514';
    ELSIF p_next='submit' AND (p_error IS NULL
        OR NOT EXISTS(SELECT FROM attempts WHERE request_id=hold.request_id AND state='rejected')
        OR EXISTS(SELECT FROM attempts WHERE request_id=hold.request_id AND state<>'rejected')) THEN
        RAISE EXCEPTION 'Cannot prove rejection' USING ERRCODE='23514';
    ELSIF p_next IN ('poll','store') AND NOT EXISTS(SELECT FROM attempts WHERE request_id=hold.request_id
         AND state=CASE WHEN p_next='poll' THEN 'accepted' ELSE 'succeeded' END) THEN
        RAISE EXCEPTION 'Missing supplier evidence' USING ERRCODE='23514';
    END IF;
    IF p_error IS NOT NULL AND p_next NOT IN ('done','review') THEN
        IF ctrl.retry_count>=ctrl.max_retries THEN p_next:='review';
        ELSE ctrl.retry_count:=ctrl.retry_count+1; END IF;
    END IF;
    UPDATE task_control SET step=p_next,retry_count=ctrl.retry_count,last_error=p_error,
           lease_token=NULL,lease_until=NULL,
           next_run_at=CASE WHEN p_next NOT IN ('review','done')
                            THEN least(deadline_at,stamp+make_interval(secs=>p_delay_seconds)) END
     WHERE task_id=p_task;
END $$;
REVOKE EXECUTE ON FUNCTION check_media_owner(bigint,uuid,uuid), check_file_policy(), check_request_file(),
    check_callback(), check_delivery_attempt(), claim_task(bigint,bigint,integer),
    finish_task_step(bigint,uuid,text,integer,text) FROM PUBLIC;
COMMIT;
