-- P1 | 在资金事务中绑定路由、最终用量和已封版费率。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
DO $$ BEGIN
    IF obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       THEN RAISE EXCEPTION 'Standalone v1 with P0 required'; END IF;
END $$;

-- 锁顺序同钱包。对同单的上游发起、追加销售明细、清算、取消完全串行化。
CREATE FUNCTION lock_task(req uuid) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
BEGIN
    PERFORM t.id FROM requests q JOIN open_generations g ON g.id=q.generation_id
        JOIN generate_tasks t ON t.id=g.task_id WHERE q.id=req FOR NO KEY UPDATE OF t;
    IF NOT FOUND THEN RAISE EXCEPTION 'No linked task'; END IF;
END $$;
CREATE FUNCTION require_hold() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp AS $$
BEGIN
    PERFORM lock_task(NEW.request_id);
    IF NOT EXISTS(SELECT FROM reservations WHERE request_id=NEW.request_id AND state='held')
       THEN RAISE EXCEPTION 'No active reservation'; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER attempt_funding BEFORE INSERT ON attempts FOR EACH ROW EXECUTE FUNCTION require_hold();

CREATE FUNCTION check_line() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp AS $$
BEGIN
    IF NOT EXISTS(SELECT FROM meters WHERE code=NEW.meter AND source IN ('either',NEW.source))
       THEN RAISE EXCEPTION 'Meter origin mismatch'; END IF;
    IF NEW.attempt_id IS NULL THEN
        PERFORM lock_task(NEW.request_id);
        IF NOT EXISTS(SELECT FROM requests q JOIN reservations r ON r.request_id=q.id
                      WHERE q.id=NEW.request_id AND r.state='held' AND q.sale_tariff_id=NEW.tariff_id)
           THEN RAISE EXCEPTION 'Sale closed or mismatched'; END IF;
    ELSIF NOT EXISTS(SELECT FROM attempts a WHERE a.id=NEW.attempt_id AND a.cost_tariff_id=NEW.tariff_id
                     AND a.request_id=NEW.request_id) THEN RAISE EXCEPTION 'Wrong procurement rate';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER line_gate BEFORE INSERT ON bill_lines FOR EACH ROW EXECUTE FUNCTION check_line();
CREATE TRIGGER line_keep BEFORE UPDATE OR DELETE ON bill_lines FOR EACH ROW EXECUTE FUNCTION immutable_row();

-- 观测请求不动钱包。已挂 GT 的用量只允许在冻结期内追加，和清算互斥。
CREATE FUNCTION guard_usage() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp AS $$
BEGIN
    IF EXISTS(SELECT FROM requests WHERE id=NEW.request_id AND generation_id IS NOT NULL) THEN
        PERFORM lock_task(NEW.request_id);
        IF NOT EXISTS(SELECT FROM reservations WHERE request_id=NEW.request_id AND state='held')
           THEN RAISE EXCEPTION 'Usage closed'; END IF;
    END IF;
    RETURN NEW;
END $$;
DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['io_items','image_usage','audio_usage','video_usage'] LOOP
        EXECUTE format('CREATE TRIGGER usage_open BEFORE INSERT ON hs_mm.%I FOR EACH ROW EXECUTE FUNCTION hs_mm.guard_usage()',t);
        EXECUTE format('CREATE TRIGGER usage_keep BEFORE UPDATE OR DELETE ON hs_mm.%I FOR EACH ROW EXECUTE FUNCTION hs_mm.immutable_row()',t);
    END LOOP;
END $$;

CREATE FUNCTION validate_usage(q requests) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp AS $$
BEGIN
    IF EXISTS(
      SELECT FROM ports p LEFT JOIN io_items i
        ON i.request_id=q.id AND i.accepted_at=q.created_at AND i.direction=p.direction AND i.role=p.role
      WHERE p.capability_id=q.capability_id GROUP BY p.capability_id,p.direction,p.role
      HAVING count(i.item_no) NOT BETWEEN p.min_count AND p.max_count
    ) THEN RAISE EXCEPTION 'Wrong input or output count'; END IF;
    IF EXISTS(
      SELECT FROM io_items i WHERE i.request_id=q.id AND i.accepted_at=q.created_at
      AND CASE i.modality
          WHEN 'image' THEN NOT EXISTS(SELECT FROM image_usage m WHERE m.request_id=q.id AND m.accepted_at=q.created_at AND m.item_no=i.item_no)
          WHEN 'audio' THEN NOT EXISTS(SELECT FROM audio_usage m WHERE m.request_id=q.id AND m.accepted_at=q.created_at AND m.item_no=i.item_no)
          WHEN 'video' THEN NOT EXISTS(SELECT FROM video_usage m WHERE m.request_id=q.id AND m.accepted_at=q.created_at AND m.item_no=i.item_no)
          ELSE false END
    ) THEN RAISE EXCEPTION 'Missing media measurement'; END IF;
    -- 只比较与媒体事实同口径的销售用量。原生单位、合成字符、处理次数由适配器提供独立证据。
    IF EXISTS(
      WITH measured AS (
        SELECT i.direction,i.modality,im.width_px::numeric*im.height_px AS pixels,
               au.duration_ms AS audio_ms,au.audio_tokens,vi.duration_ms AS video_ms,
               vi.generated_ms,vi.frame_count
          FROM io_items i
          LEFT JOIN image_usage im USING(request_id,accepted_at,item_no)
          LEFT JOIN audio_usage au USING(request_id,accepted_at,item_no)
          LEFT JOIN video_usage vi USING(request_id,accepted_at,item_no)
         WHERE i.request_id=q.id AND i.accepted_at=q.created_at
      ), facts AS (
        SELECT k.meter,sum(k.v) AS actual,bool_or(k.v IS NULL) AS incomplete
          FROM measured m CROSS JOIN LATERAL (VALUES
            ('image.in',m.modality='image' AND m.direction='in',1),
            ('image.out',m.modality='image' AND m.direction='out',1),
            ('image.pixels',m.modality='image',m.pixels),
            ('audio.in_ms',m.modality='audio' AND m.direction='in',m.audio_ms),
            ('audio.out_ms',m.modality='audio' AND m.direction='out',m.audio_ms),
            ('audio.in_tokens',m.modality='audio' AND m.direction='in',m.audio_tokens),
            ('audio.out_tokens',m.modality='audio' AND m.direction='out',m.audio_tokens),
            ('video.in_ms',m.modality='video' AND m.direction='in',m.video_ms),
            ('video.out_ms',m.modality='video' AND m.direction='out',m.video_ms),
            ('video.generated_ms',m.modality='video' AND m.direction='out',m.generated_ms),
            ('video.frames',m.modality='video',m.frame_count)
          ) k(meter,applies,v) WHERE k.applies GROUP BY k.meter
        UNION ALL VALUES ('api.calls',1,false),('task.count',1,false)
      ), billed AS (
        SELECT l.meter,sum(l.quantity) AS units FROM bill_lines l
          WHERE l.request_id=q.id AND l.accepted_at=q.created_at AND l.attempt_id IS NULL
            AND l.meter IN ('image.in','image.out','image.pixels','audio.in_ms','audio.out_ms',
                'audio.in_tokens','audio.out_tokens','video.in_ms','video.out_ms','video.generated_ms',
                'video.frames','api.calls','task.count') GROUP BY l.meter
      )
      SELECT FROM billed b LEFT JOIN facts f USING(meter)
        WHERE f.incomplete OR b.units<>coalesce(f.actual,0)
    ) THEN RAISE EXCEPTION 'Meter count inconsistent with request'; END IF;
END $$;

CREATE FUNCTION capture_request(req uuid) RETURNS reservations LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp AS $$
DECLARE q requests; r reservations; factor numeric; sale numeric; points bigint;
BEGIN
    PERFORM lock_task(req);
    SELECT * INTO STRICT q FROM requests WHERE id=req;
    SELECT * INTO STRICT r FROM reservations WHERE request_id=req;
    IF r.state IN ('captured','refunded') THEN RETURN r; END IF;
    IF r.state<>'held' OR NOT EXISTS(SELECT FROM attempts WHERE request_id=req AND state='succeeded')
        THEN RAISE EXCEPTION 'No held successful execution'; END IF;
    PERFORM validate_usage(q);
    SELECT multiplier INTO STRICT factor FROM tariffs WHERE id=q.sale_tariff_id AND sealed AND enabled;
    IF factor IS NOT NULL THEN
        SELECT c.amount*c.fx_to_cny*factor INTO STRICT sale FROM attempts a
            JOIN cost_receipts c ON c.attempt_id=a.id WHERE a.request_id=req AND a.state='succeeded';
    ELSE
        IF EXISTS(SELECT FROM rates r0 WHERE r0.tariff_id=q.sale_tariff_id AND r0.required
                  AND NOT EXISTS(SELECT FROM bill_lines l WHERE l.request_id=req AND l.accepted_at=q.created_at
                    AND l.attempt_id IS NULL AND l.meter=r0.meter))
          THEN RAISE EXCEPTION 'Missing required sale meter'; END IF;
        SELECT sum(amount) INTO sale FROM line_amounts WHERE request_id=req
            AND accepted_at=q.created_at AND attempt_id IS NULL;
    END IF;
    IF sale IS NULL THEN RAISE EXCEPTION 'Missing sale evidence'; END IF;
    -- 精确整除与余数避免 numeric 除法先舍入，禁止逐行向上取积分。
    points:=div(sale,q.point_value_cny)+CASE WHEN mod(sale,q.point_value_cny)=0 THEN 0 ELSE 1 END;
    SELECT w.* INTO STRICT r FROM apply_wallet(req,'capture',points) w;
    RETURN r;
END $$;

-- 每笔请求一行。回执缺失与已确认零成本严格分开，尝试先聚合再关联，避免重复计算。
CREATE VIEW request_report AS
 SELECT q.id,q.created_at,q.user_id,q.application_id,q.key_id,c.publication_id,c.version,
        c.operation,c.execution,t.task_id,t.status,t.submitted_at,t.started_at,t.finished_at,t.error_code,
        a.provider_id,a.channel_id,a.http_status,a.first_ms,
        CASE WHEN r.state='captured' THEN r.charged_points ELSE 0 END AS net_points,
        r.state AS money_state, costs.known_cny,costs.missing_receipts
 FROM requests q JOIN capabilities c ON c.id=q.capability_id
 LEFT JOIN open_generations g ON g.id=q.generation_id LEFT JOIN generate_tasks t ON t.id=g.task_id
 LEFT JOIN reservations r ON r.request_id=q.id
 LEFT JOIN LATERAL (SELECT b.channel_id,s.provider_id,b.http_status,b.first_ms FROM attempts b
         JOIN routes s ON s.id=b.route_id WHERE b.request_id=q.id ORDER BY b.attempt_no DESC LIMIT 1) a ON true
 LEFT JOIN LATERAL (SELECT sum(cr.amount*cr.fx_to_cny) AS known_cny,
        count(*) FILTER(WHERE cr.attempt_id IS NULL AND b.state<>'rejected') AS missing_receipts
        FROM attempts b LEFT JOIN cost_receipts cr ON cr.attempt_id=b.id WHERE b.request_id=q.id) costs ON true;

CREATE TABLE daily_usage (
    day_utc date NOT NULL, -- 按受理日归属，UTC
    application_id uuid NOT NULL REFERENCES open_applications, -- 统计应用
    key_id uuid REFERENCES open_api_keys, -- 控制台为空
    capability_id bigint NOT NULL REFERENCES capabilities, -- 模型能力及版本
    request_count bigint NOT NULL CHECK(request_count>=0), -- 去重业务笔数
    succeeded bigint NOT NULL CHECK(succeeded BETWEEN 0 AND request_count), -- 当前成功笔数
    net_points numeric(38,0) NOT NULL CHECK(net_points>=0 AND net_points<'Infinity'::numeric), -- 退款后的净扣积分
    refreshed_at timestamptz NOT NULL DEFAULT statement_timestamp(), -- 最近重算时间
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, -- 汇总行内部标识
    UNIQUE NULLS NOT DISTINCT(day_utc,application_id,key_id,capability_id)
);
CREATE INDEX daily_app ON daily_usage(application_id,day_utc DESC);
CREATE FUNCTION refresh_day(d date) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp SET TimeZone='UTC' AS $$
BEGIN
    IF d IS NULL OR NOT isfinite(d) OR current_setting('transaction_isolation')<>'read committed'
        THEN RAISE EXCEPTION 'Expected a finite day and READ COMMITTED'; END IF;
    PERFORM pg_advisory_xact_lock(hashtext('hs_mm.daily'),d-date '2000-01-01');
    DELETE FROM daily_usage WHERE day_utc=d;
    INSERT INTO daily_usage(day_utc,application_id,key_id,capability_id,request_count,succeeded,net_points)
    SELECT d,q.application_id,q.key_id,q.capability_id,count(*),count(*) FILTER(WHERE t.status='success'),
           sum(CASE WHEN r.state='captured' THEN r.charged_points ELSE 0 END)
    FROM requests q JOIN open_generations g ON g.id=q.generation_id
    JOIN generate_tasks t ON t.id=g.task_id JOIN reservations r ON r.request_id=q.id
    WHERE q.created_at>=d::timestamptz AND q.created_at<(d+1)::timestamptz
    GROUP BY q.application_id,q.key_id,q.capability_id;
END $$;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA hs_mm FROM PUBLIC;
COMMIT;
