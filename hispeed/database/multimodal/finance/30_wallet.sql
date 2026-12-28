-- HiSpeed standalone v1 · 仅设计演练。旧 GT 和本函数绝不能对同一单并行记账。
-- 安装只新增 hs_mm 对象。仅未来显式调用入口时才写旧表。调用契约见 finance/README.md。
BEGIN;
SET LOCAL search_path = pg_catalog, hs_mm, hidata_common, pg_temp;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '60s';
DO $$ BEGIN
    IF current_setting('server_version_num')::int < 160000
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR to_regclass('hs_mm.requests') IS NULL OR to_regclass('hs_mm.attempts') IS NULL
    THEN RAISE EXCEPTION 'Requires standalone v1 and hs_mm P0/P1'; END IF;
END $$;

CREATE TABLE hs_mm.reservations (
    request_id uuid PRIMARY KEY REFERENCES hs_mm.requests(id),
    task_id bigint NOT NULL UNIQUE REFERENCES hidata_common.generate_tasks(id),
    user_id bigint NOT NULL REFERENCES hidata_common.user_point_accounts(user_id),
    quoted_points bigint NOT NULL CHECK (quoted_points >= 0),
    point_value_cny numeric NOT NULL CHECK (point_value_cny > 0 AND point_value_cny < 'Infinity'::numeric),
    state text NOT NULL DEFAULT 'held' CHECK (state IN ('held','captured','released','refunded')),
    calculated_points bigint CHECK (calculated_points >= 0),
    charged_points bigint NOT NULL DEFAULT 0 CHECK (charged_points BETWEEN 0 AND quoted_points),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    hold_until timestamptz NOT NULL DEFAULT (statement_timestamp() + interval '24 hours'),
    updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    CHECK (isfinite(hold_until) AND hold_until > created_at),
    CHECK (CASE WHEN state IN ('captured','refunded')
                THEN calculated_points IS NOT NULL AND charged_points = least(calculated_points,quoted_points)
                ELSE calculated_points IS NULL AND charged_points = 0 END)
);
CREATE INDEX reservations_owner_time ON hs_mm.reservations (user_id,created_at DESC,request_id);
CREATE INDEX reservations_review ON hs_mm.reservations (hold_until,request_id) WHERE state = 'held';
COMMENT ON TABLE hs_mm.reservations IS '请求预留单。只记录本路径受理的 GT，余额仍以原积分钱包为准';
COMMENT ON COLUMN hs_mm.reservations.request_id IS '已绑定 GT 的受理请求，一请求最多一张预留单';
COMMENT ON COLUMN hs_mm.reservations.task_id IS '原 generate_tasks 行主键，区别于公开 GT 任务号';
COMMENT ON COLUMN hs_mm.reservations.user_id IS '扣款钱包所属用户，按应用所有者校验';
COMMENT ON COLUMN hs_mm.reservations.quoted_points IS '受理时用户确认的整数积分上限，含零价任务';
COMMENT ON COLUMN hs_mm.reservations.point_value_cny IS '受理时每积分人民币金额，保留原快照全部小数位';
COMMENT ON COLUMN hs_mm.reservations.state IS 'held 已冻结，captured 已清算，released 已全额解冻，refunded 清算后已全退';
COMMENT ON COLUMN hs_mm.reservations.calculated_points IS '整单销售金额换算并上取整后的未封顶积分，仅发生清算后存在';
COMMENT ON COLUMN hs_mm.reservations.charged_points IS '封顶后历史实扣，退款后仍保留。当前净扣仅 captured 时取此值';
COMMENT ON COLUMN hs_mm.reservations.created_at IS '预留建立时间';
COMMENT ON COLUMN hs_mm.reservations.hold_until IS '待核查时间，默认 24 小时。过期不能单独作为释放凭据';
COMMENT ON COLUMN hs_mm.reservations.updated_at IS '最近一次资金状态变化时间';

CREATE TABLE hs_mm.reservation_events (
    request_id uuid NOT NULL REFERENCES hs_mm.reservations(request_id),
    action text NOT NULL CHECK (action IN ('hold','capture','release','refund')),
    transaction_id bigint UNIQUE REFERENCES hidata_common.point_transactions(id),
    delta_available bigint NOT NULL,
    delta_frozen bigint NOT NULL,
    balance_after bigint NOT NULL CHECK (balance_after >= 0),
    frozen_after bigint NOT NULL CHECK (frozen_after >= 0),
    reason text,
    lot_snapshot jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(lot_snapshot) = 'object'),
    recorded_by text NOT NULL DEFAULT session_user,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (request_id,action),
    CHECK ((transaction_id IS NULL) = (delta_available = 0)),
    CHECK ((reason IS NOT NULL) = (action IN ('release','refund'))),
    CHECK (reason ~ '^[a-z][a-z0-9_]{0,63}$'),
    CHECK (CASE action WHEN 'hold' THEN delta_available <= 0 AND delta_frozen = -delta_available
                       WHEN 'capture' THEN delta_available BETWEEN 0 AND -delta_frozen
                       WHEN 'release' THEN delta_available >= 0 AND delta_frozen = -delta_available
                       WHEN 'refund' THEN delta_available > 0 AND delta_frozen = 0 END)
);
CREATE INDEX reservation_events_time ON hs_mm.reservation_events USING brin (recorded_at);
COMMENT ON TABLE hs_mm.reservation_events IS '仅追加的请求资金事件，联合主键同时约束每个动作幂等';
COMMENT ON COLUMN hs_mm.reservation_events.request_id IS '预留单 ID，沿用请求 ID';
COMMENT ON COLUMN hs_mm.reservation_events.action IS 'hold 冻结，capture 清算并退差，release 解冻，refund 实扣全退';
COMMENT ON COLUMN hs_mm.reservation_events.transaction_id IS '对应旧可用积分流水。零可用变动时不虚构流水';
COMMENT ON COLUMN hs_mm.reservation_events.delta_available IS '本次可用积分增减，扣除为负';
COMMENT ON COLUMN hs_mm.reservation_events.delta_frozen IS '本次冻结积分增减，冻结为正';
COMMENT ON COLUMN hs_mm.reservation_events.balance_after IS '操作后可用积分';
COMMENT ON COLUMN hs_mm.reservation_events.frozen_after IS '操作后全账户冻结积分';
COMMENT ON COLUMN hs_mm.reservation_events.reason IS '释放或退款原因码，仅小写字母数字下划线，不存上游原文';
COMMENT ON COLUMN hs_mm.reservation_events.lot_snapshot IS '本次积分批次分配或退回的不可变凭据，兼容会员积分元数据';
COMMENT ON COLUMN hs_mm.reservation_events.recorded_by IS '数据库会话账号，实际人或任务身份另记业务审计';
COMMENT ON COLUMN hs_mm.reservation_events.recorded_at IS '本次资金事件发生时间';

CREATE FUNCTION hs_mm.guard_reservation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'reservations' THEN
        IF ROW(NEW.request_id,NEW.task_id,NEW.user_id,NEW.quoted_points,NEW.point_value_cny,NEW.created_at,NEW.hold_until)
            IS NOT DISTINCT FROM
           ROW(OLD.request_id,OLD.task_id,OLD.user_id,OLD.quoted_points,OLD.point_value_cny,OLD.created_at,OLD.hold_until)
           AND ((OLD.state = 'held' AND NEW.state IN ('captured','released'))
             OR (OLD.state = 'captured' AND NEW.state = 'refunded' AND OLD.charged_points > 0
                 AND NEW.calculated_points = OLD.calculated_points))
        THEN RETURN NEW; END IF;
    END IF;
    RAISE EXCEPTION 'immutable wallet history or invalid transition';
END $$;
CREATE TRIGGER protect_reservation BEFORE UPDATE ON hs_mm.reservations
FOR EACH ROW EXECUTE FUNCTION hs_mm.guard_reservation();
CREATE TRIGGER keep_reservation BEFORE DELETE OR TRUNCATE ON hs_mm.reservations
FOR EACH STATEMENT EXECUTE FUNCTION hs_mm.guard_reservation();
CREATE TRIGGER keep_reservation_events BEFORE UPDATE OR DELETE OR TRUNCATE ON hs_mm.reservation_events
FOR EACH STATEMENT EXECUTE FUNCTION hs_mm.guard_reservation();

-- 允许一个事务中既受理又完成。提交前检查最终状态和每个动作的资金方向、数额及旧流水链接。
CREATE FUNCTION hs_mm.check_reservation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, hs_mm, hidata_common, pg_temp AS $$
DECLARE
    r hs_mm.reservations;
    ok boolean;
BEGIN
    SELECT * INTO STRICT r FROM hs_mm.reservations WHERE request_id = NEW.request_id;
    SELECT count(*) = CASE r.state WHEN 'held' THEN 1 WHEN 'refunded' THEN 3 ELSE 2 END
       AND bool_and(CASE e.action
          WHEN 'hold' THEN e.delta_frozen = r.quoted_points
          WHEN 'capture' THEN r.state IN ('captured','refunded') AND e.delta_frozen = -r.quoted_points
                              AND e.delta_available = r.quoted_points - r.charged_points
          WHEN 'release' THEN r.state = 'released' AND e.delta_available = r.quoted_points
          WHEN 'refund' THEN r.state = 'refunded' AND e.delta_available = r.charged_points END
          AND (e.transaction_id IS NULL OR
               ROW(p.user_id,p.related_type,p.related_id,p.change_amount,p.balance_after,p.transaction_type)
               IS NOT DISTINCT FROM
               ROW(r.user_id,'generate_task'::varchar,r.task_id,e.delta_available,e.balance_after,
                   (CASE e.action WHEN 'hold' THEN 'task_cost' WHEN 'capture' THEN 'task_adjustment'
                                  ELSE 'task_refund' END)::varchar)))
    INTO ok FROM hs_mm.reservation_events e LEFT JOIN hidata_common.point_transactions p ON p.id = e.transaction_id
    WHERE e.request_id = r.request_id;
    IF ok IS NOT TRUE THEN RAISE EXCEPTION 'wallet event chain mismatch'; END IF;
    IF NOT EXISTS (
        SELECT FROM hs_mm.requests x
        JOIN hidata_common.open_generations g ON g.id=x.generation_id AND g.application_id=x.application_id
        JOIN hidata_common.generate_tasks t ON t.id=g.task_id
        WHERE x.id=r.request_id AND x.user_id=r.user_id AND t.user_id=r.user_id AND t.id=r.task_id
          AND g.key_id IS NOT DISTINCT FROM x.key_id AND x.point_value_cny=r.point_value_cny
          AND t.quoted_point=r.quoted_points
          AND t.cost_point=CASE WHEN r.state='captured' THEN r.charged_points ELSE 0 END
          AND CASE r.state WHEN 'held' THEN t.status IN ('pending','processing')
                           WHEN 'captured' THEN t.status='success'
                           ELSE t.status IN ('failed','cancelled') END
    ) THEN RAISE EXCEPTION 'task and reservation disagree'; END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER verify_reservation AFTER INSERT OR UPDATE ON hs_mm.reservations
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION hs_mm.check_reservation();
CREATE CONSTRAINT TRIGGER verify_reservation_event AFTER INSERT ON hs_mm.reservation_events
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION hs_mm.check_reservation();

-- 已持有 owner 锁且本单 GT 已挂接。按原 Key 家族核算，对旧单逐笔使用其自己的积分单价。
CREATE FUNCTION hs_mm.check_key_hold(p_application uuid, p_key uuid) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, hs_mm, hidata_common, pg_temp AS $$
DECLARE
    family uuid;
    ceiling_cny numeric;
    committed_cny numeric;
    invalid boolean;
BEGIN
    SELECT k.budget_id INTO family FROM hidata_common.open_api_keys k
    LEFT JOIN hs_mm.key_validity v ON v.key_id=k.id
    WHERE k.id=p_key AND k.application_id=p_application AND k.active
      AND (v.expires_at IS NULL OR v.expires_at>clock_timestamp()) FOR SHARE OF k;
    IF NOT FOUND THEN RAISE EXCEPTION 'invalid_api_key'; END IF;
    IF family IS NULL THEN RETURN; END IF; -- 旧密钥未配置预算
    SELECT spend_limit_cny INTO STRICT ceiling_cny FROM hidata_common.open_api_key_budgets
    WHERE id=family AND application_id=p_application FOR SHARE;
    IF ceiling_cny IS NULL THEN RETURN; END IF;
    IF NOT (ceiling_cny > 0 AND ceiling_cny < 'Infinity'::numeric) THEN RAISE EXCEPTION 'invalid_key_limit'; END IF;

    WITH history AS (
        SELECT t.cost_point,t.quoted_point,
               CASE WHEN t.status IN ('pending','processing') THEN greatest(t.quoted_point,t.cost_point)
                    ELSE t.cost_point END AS exposure,
               (t.pricing_snapshot #>> '{policy,point_value_cny}')::numeric AS unit
        FROM hidata_common.open_api_keys k
        JOIN hidata_common.open_generations g ON g.key_id=k.id AND g.application_id=k.application_id
        JOIN hidata_common.generate_tasks t ON t.id=g.task_id
        WHERE k.application_id=p_application AND k.budget_id=family
    )
    SELECT sum(exposure * unit),bool_or(cost_point < 0 OR quoted_point < 0
           OR (exposure > 0 AND (unit IS NULL OR unit <= 0 OR unit >= 'Infinity'::numeric)))
    INTO committed_cny,invalid FROM history;
    IF invalid IS DISTINCT FROM false OR committed_cny IS NULL THEN RAISE EXCEPTION 'invalid_key_history'; END IF;
    IF committed_cny > ceiling_cny THEN RAISE EXCEPTION 'key_spend_limit_exceeded'; END IF;
END $$;

-- 钱包已锁。遵循 membership_points_service.track_transaction 的先到期先扣、反向退回规则。
-- p_skip 为清算时已经退回的差额，结后全退时只能退其余批次，原批次到期日不变。
CREATE FUNCTION hs_mm.wallet_lots(p_user bigint, p_balance bigint, p_delta bigint,
                                 p_origin hs_mm.reservation_events, p_skip bigint)
RETURNS jsonb LANGUAGE plpgsql SET search_path = pg_catalog, hs_mm, hidata_common, pg_temp AS $$
DECLARE
    lot hidata_common.point_transactions;
    remaining bigint := abs(p_delta);
    used bigint;
    available bigint;
    tagged numeric := 0;
    allocations jsonb := '[]';
    details jsonb := '{}';
    part jsonb;
BEGIN
    IF p_delta = 0 THEN RETURN details; END IF;
    IF p_delta < 0 THEN
        FOR lot IN SELECT * FROM hidata_common.point_transactions
            WHERE user_id=p_user AND metadata ? 'lot_remaining'
              AND metadata->'lot_remaining' IS DISTINCT FROM '0'::jsonb
            ORDER BY (metadata->>'lot_expires_at')::timestamptz,id FOR UPDATE
        LOOP
            available := (lot.metadata->>'lot_remaining')::bigint;
            IF jsonb_typeof(lot.metadata->'lot_remaining') IS DISTINCT FROM 'number'
               OR available NOT BETWEEN 1 AND lot.change_amount
               OR ((lot.metadata->>'lot_expires_at')::timestamptz > clock_timestamp()) IS NOT TRUE
            THEN RAISE EXCEPTION 'invalid or expired point lot, run sync_account'; END IF;
            tagged := tagged + available;
            IF tagged > p_balance THEN RAISE EXCEPTION 'point lots exceed wallet'; END IF;
            used := least(remaining,available);
            IF used > 0 THEN
                UPDATE hidata_common.point_transactions SET metadata =
                    jsonb_set(metadata,'{lot_remaining}',to_jsonb(available-used)) WHERE id=lot.id;
                allocations := allocations || jsonb_build_object('lot_id',lot.id,'points',used,'returned',0);
                remaining := remaining-used;
            END IF;
        END LOOP;
        IF allocations <> '[]'::jsonb THEN details := jsonb_build_object('point_allocations',allocations); END IF;
        IF remaining > 0 THEN details := details || jsonb_build_object('untagged_points',remaining); END IF;
        RETURN details;
    END IF;

    details := jsonb_build_object('reservation_id',p_origin.transaction_id);
    available := coalesce((p_origin.lot_snapshot->>'untagged_points')::bigint,0);
    used := least(remaining,greatest(0,available-p_skip));
    p_skip := greatest(0,p_skip-available);
    IF used > 0 THEN
        details := details || jsonb_build_object('untagged_returns',jsonb_build_array(
            jsonb_build_object('cost_id',p_origin.transaction_id,'points',used)));
        remaining := remaining-used;
    END IF;
    FOR part IN SELECT value FROM jsonb_array_elements(p_origin.lot_snapshot->'point_allocations')
        WITH ORDINALITY ORDER BY ordinality DESC
    LOOP
        EXIT WHEN remaining=0;
        available := (part->>'points')::bigint;
        used := least(remaining,greatest(0,available-p_skip));
        p_skip := greatest(0,p_skip-available);
        IF used = 0 THEN CONTINUE; END IF;
        SELECT * INTO STRICT lot FROM hidata_common.point_transactions
        WHERE id=(part->>'lot_id')::bigint AND user_id=p_user FOR UPDATE;
        available := (lot.metadata->>'lot_remaining')::bigint;
        IF jsonb_typeof(lot.metadata->'lot_remaining') IS DISTINCT FROM 'number'
           OR available NOT BETWEEN 0 AND lot.change_amount-used
           OR lot.metadata->>'lot_expires_at' IS NULL
        THEN RAISE EXCEPTION 'inconsistent returned lot'; END IF;
        UPDATE hidata_common.point_transactions SET metadata =
            jsonb_set(metadata,'{lot_remaining}',to_jsonb(available+used)) WHERE id=lot.id;
        allocations := allocations || jsonb_build_object('cost_id',p_origin.transaction_id,
                                                          'lot_id',lot.id,'points',used);
        remaining := remaining-used;
    END LOOP;
    IF remaining <> 0 OR p_skip <> 0 THEN RAISE EXCEPTION 'point allocation mismatch'; END IF;
    IF allocations <> '[]'::jsonb THEN details := details || jsonb_build_object('point_returns',allocations); END IF;
    RETURN details;
END $$;

-- 单次资金操作。入口只给受信任的钱包服务。旧准入、会员同步、执行租约、输出与回调事务见说明。
CREATE FUNCTION hs_mm.apply_wallet(p_request uuid, p_action text, p_points bigint DEFAULT NULL, p_reason text DEFAULT NULL)
RETURNS hs_mm.reservations LANGUAGE plpgsql
SET search_path = pg_catalog, hs_mm, hidata_common, pg_temp AS $$
DECLARE
    req hs_mm.requests;
    task hidata_common.generate_tasks;
    wallet hidata_common.user_point_accounts;
    r hs_mm.reservations;
    origin hs_mm.reservation_events;
    prior hs_mm.reservation_events;
    q bigint;
    amount bigint;
    da bigint;
    df bigint;
    posting bigint;
    lots jsonb;
    facts jsonb;
    stamp timestamptz;
BEGIN
    IF p_action IS NULL OR p_action NOT IN ('hold','capture','release','refund')
       OR (p_action='capture') <> (p_points IS NOT NULL) OR p_points < 0
       OR (p_action IN ('release','refund')) <> (p_reason IS NOT NULL)
       OR p_reason !~ '^[a-z][a-z0-9_]{0,63}$'
    THEN RAISE EXCEPTION 'invalid wallet command'; END IF;

    -- READ COMMITTED 下等待 owner 后的下一条语句可见上一笔提交，避免固定旧快照漏算同族额度。
    IF p_action='hold' THEN
        IF current_setting('transaction_isolation') <> 'read committed'
        THEN RAISE EXCEPTION 'admission requires READ COMMITTED'; END IF;
        SELECT u.id INTO STRICT r.user_id FROM hidata_common.users u
        JOIN hs_mm.requests x ON x.user_id=u.id WHERE x.id=p_request AND u.status=1 FOR NO KEY UPDATE OF u;
    END IF;
    SELECT t.* INTO STRICT task FROM hidata_common.generate_tasks t
    JOIN hidata_common.open_generations g ON g.task_id=t.id
    JOIN hs_mm.requests x ON x.generation_id=g.id
    WHERE x.id=p_request AND x.id=g.id FOR NO KEY UPDATE OF t;
    SELECT x.* INTO STRICT req FROM hs_mm.requests x
    JOIN hidata_common.open_generations g ON g.id=x.generation_id AND g.task_id=task.id
    JOIN hidata_common.open_applications a ON a.id=x.application_id AND a.id=g.application_id
    WHERE x.id=p_request AND x.id=g.id AND a.owner_id=x.user_id AND x.user_id=task.user_id
      AND g.key_id IS NOT DISTINCT FROM x.key_id
      AND ((g.source='api' AND g.key_id IS NOT NULL) OR (g.source='playground' AND g.key_id IS NULL))
    FOR SHARE OF g,a,x;
    IF p_action='hold' AND r.user_id IS DISTINCT FROM req.user_id THEN RAISE EXCEPTION 'owner changed'; END IF;
    q := task.quoted_point;
    IF q < 0 OR q > req.max_points OR req.point_value_cny IS NULL OR req.point_value_cny <= 0
       OR req.point_value_cny >= 'Infinity'::numeric
       OR (task.pricing_snapshot #>> '{policy,point_value_cny}')::numeric IS DISTINCT FROM req.point_value_cny
    THEN RAISE EXCEPTION 'invalid quote or point value'; END IF;

    SELECT * INTO r FROM hs_mm.reservations WHERE request_id=p_request FOR UPDATE;
    IF FOUND THEN
        IF ROW(r.task_id,r.user_id,r.quoted_points,r.point_value_cny)
            IS DISTINCT FROM ROW(task.id,req.user_id,q,req.point_value_cny)
        THEN RAISE EXCEPTION 'reservation identity mismatch'; END IF;
        SELECT * INTO prior FROM hs_mm.reservation_events WHERE request_id=p_request AND action=p_action;
        IF FOUND THEN
            IF prior.reason IS DISTINCT FROM p_reason OR
               (p_action='capture' AND r.calculated_points IS DISTINCT FROM p_points)
            THEN RAISE EXCEPTION 'wallet replay conflict'; END IF;
            RETURN r; -- 返回当前状态，包括清算后退款，不再记账
        END IF;
    END IF;

    IF p_action='hold' THEN
        IF r.request_id IS NOT NULL OR task.status <> 'pending' OR task.cost_point <> 0
           OR EXISTS (SELECT 1 FROM hidata_common.point_transactions WHERE user_id=req.user_id
                     AND related_type='generate_task' AND related_id=task.id)
        THEN RAISE EXCEPTION 'task already funded or not pending'; END IF;
        IF req.key_id IS NOT NULL THEN PERFORM hs_mm.check_key_hold(req.application_id,req.key_id); END IF;
        da := -q;
        df := q;
        INSERT INTO hs_mm.reservations(request_id,task_id,user_id,quoted_points,point_value_cny)
        VALUES(p_request,task.id,req.user_id,q,req.point_value_cny) RETURNING * INTO r;
    ELSE
        IF r.request_id IS NULL THEN RAISE EXCEPTION 'missing hold'; END IF;
        SELECT * INTO STRICT origin FROM hs_mm.reservation_events WHERE request_id=p_request AND action='hold';
        IF p_action='refund' THEN
            IF r.state <> 'captured' OR r.charged_points <= 0 OR task.status <> 'success'
               OR task.cost_point <> r.charged_points THEN RAISE EXCEPTION 'not refundable'; END IF;
            da := r.charged_points;
            df := 0;
            UPDATE hs_mm.reservations SET state='refunded',updated_at=clock_timestamp()
            WHERE request_id=p_request RETURNING * INTO r;
        ELSE
            IF r.state <> 'held' OR task.cost_point <> 0 OR task.status NOT IN ('pending','processing')
            THEN RAISE EXCEPTION 'not held'; END IF;
            -- 已锁 GT。完整方案的 attempts 插入也必须先取得同一把 GT 锁。
            -- 未知、仍在途、已经成功且待交付的尝试均不能按失败解冻。
            IF EXISTS (SELECT FROM hs_mm.attempts WHERE request_id=p_request
                       AND (state IN ('submitting','unknown','accepted')
                            OR (p_action='release' AND state='succeeded')
                            OR (p_action='capture' AND state='failed')))
               OR (p_action='capture'
                   AND EXISTS (SELECT FROM hs_mm.attempts WHERE request_id=p_request)
                   AND NOT EXISTS (SELECT FROM hs_mm.attempts WHERE request_id=p_request AND state='succeeded'))
            THEN RAISE EXCEPTION 'upstream attempt not reconciled'; END IF;
            df := -q;
            IF p_action='capture' THEN
                IF task.status <> 'processing' THEN RAISE EXCEPTION 'task not executing'; END IF;
                amount := least(q,p_points);
                da := q-amount;
                UPDATE hs_mm.reservations SET state='captured',calculated_points=p_points,
                    charged_points=amount,updated_at=clock_timestamp() WHERE request_id=p_request RETURNING * INTO r;
            ELSE
                IF p_reason='cancelled' AND task.status <> 'pending' THEN RAISE EXCEPTION 'not cancellable'; END IF;
                da := q;
                UPDATE hs_mm.reservations SET state='released',updated_at=clock_timestamp()
                WHERE request_id=p_request RETURNING * INTO r;
            END IF;
        END IF;
    END IF;

    -- 可用和冻结在同一行条件更新。任意后续异常连同任务状态、会员批次、流水、预留一起回滚。
    UPDATE hidata_common.user_point_accounts SET balance=balance+da,frozen_balance=frozen_balance+df,
        updated_at=clock_timestamp()
    WHERE user_id=req.user_id AND balance >= greatest(-da,0) AND frozen_balance >= greatest(-df,0)
    RETURNING * INTO wallet;
    IF NOT FOUND THEN RAISE EXCEPTION 'insufficient available or frozen points'; END IF;
    lots := hs_mm.wallet_lots(req.user_id,wallet.balance-da,da,origin,
                              CASE WHEN p_action='refund' THEN q-r.charged_points ELSE 0 END);
    stamp := clock_timestamp();
    facts := jsonb_build_object('task_id',task.task_id,'quoted_point',q,'status',
        CASE r.state WHEN 'held' THEN 'frozen' WHEN 'captured' THEN 'settled' ELSE 'refunded' END);
    IF p_action='capture' THEN
        facts := facts || jsonb_build_object('calculated_point',p_points,'charged_point',amount,
                                             'adjustment_point',da,'overage_policy','cap_at_quote');
    END IF;
    IF p_action <> 'hold' AND q > 0 THEN
        UPDATE hidata_common.point_transactions SET metadata=metadata || facts
        WHERE id=origin.transaction_id AND user_id=req.user_id AND transaction_type='task_cost'
          AND related_type='generate_task' AND related_id=task.id AND change_amount=-q
          AND metadata->>'task_id'=task.task_id AND (metadata->>'quoted_point')::bigint=q
          AND metadata->>'status' = CASE WHEN p_action='refund' THEN 'settled' ELSE 'frozen' END;
        IF NOT FOUND THEN RAISE EXCEPTION 'inconsistent original hold'; END IF;
    END IF;
    IF da <> 0 THEN
        INSERT INTO hidata_common.point_transactions(user_id,transaction_no,transaction_type,change_amount,
                      balance_after,related_type,related_id,description,metadata,created_at)
        VALUES (req.user_id,'PT'||upper(replace(gen_random_uuid()::text,'-','')),
                CASE p_action WHEN 'hold' THEN 'task_cost' WHEN 'capture' THEN 'task_adjustment' ELSE 'task_refund' END,
                da,wallet.balance,'generate_task',task.id,
                CASE p_action WHEN 'hold' THEN '生成任务积分冻结' WHEN 'capture' THEN '生成任务结算退回差额'
                     WHEN 'release' THEN '生成任务解冻' ELSE '生成任务结算后退款' END,
                facts || lots,stamp) RETURNING id INTO posting;
    END IF;
    IF p_action='capture' THEN
        UPDATE hidata_common.generate_tasks SET status='success',progress=100,cost_point=amount,
            finished_at=stamp,updated_at=stamp,
            pricing_snapshot=jsonb_set(pricing_snapshot,'{settlement_result}',
                coalesce(pricing_snapshot->'settlement_result','{}'::jsonb) ||
                jsonb_build_object('quoted_point',q,'calculated_point',p_points,'charged_point',amount,
                                   'capped_at_quote',amount<p_points))
        WHERE id=task.id;
    ELSIF p_action IN ('release','refund') THEN
        UPDATE hidata_common.generate_tasks SET status=CASE WHEN p_action='release' AND p_reason='cancelled'
            THEN 'cancelled' ELSE 'failed' END,cost_point=0,error_code=upper(p_reason),finished_at=stamp,updated_at=stamp
        WHERE id=task.id;
    END IF;
    INSERT INTO hs_mm.reservation_events(request_id,action,transaction_id,delta_available,delta_frozen,
                                         balance_after,frozen_after,reason,lot_snapshot,recorded_at)
    VALUES (p_request,p_action,posting,da,df,wallet.balance,wallet.frozen_balance,p_reason,lots,stamp);
    RETURN r;
END $$;

REVOKE ALL ON TABLE hs_mm.reservations, hs_mm.reservation_events FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION hs_mm.guard_reservation(), hs_mm.check_reservation(),
    hs_mm.check_key_hold(uuid,uuid), hs_mm.wallet_lots(bigint,bigint,bigint,hs_mm.reservation_events,bigint),
    hs_mm.apply_wallet(uuid,text,bigint,text) FROM PUBLIC;
COMMIT;
