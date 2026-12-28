-- P1 | HTTP 按发生时间分区，其余按原请求受理时间分区。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
DO $$ BEGIN
    IF obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       THEN RAISE EXCEPTION 'Standalone v1 with P0 required'; END IF;
END $$;
SET LOCAL TIME ZONE 'UTC';
CREATE TABLE http_logs (
    occurred_at timestamptz NOT NULL DEFAULT statement_timestamp(), -- HTTP 到达时间
    trace_id uuid NOT NULL DEFAULT gen_random_uuid(), -- 单次传输追踪号
    request_id uuid REFERENCES requests, -- 逻辑请求，拒绝或未解析时可空
    path_template text NOT NULL, -- 路由模板，不含查询参数
    kind text NOT NULL, -- 提交、轮询、下载、报价等
    outcome text NOT NULL CHECK(outcome IN ('accepted','replayed','ok','rejected','error')), -- 传输结果
    http_status smallint NOT NULL CHECK(http_status BETWEEN 100 AND 599), -- 网关应答码
    elapsed_ms bigint NOT NULL CHECK(elapsed_ms>=0), -- 本次 HTTP 总耗时
    first_ms bigint CHECK(first_ms BETWEEN 0 AND elapsed_ms), -- 首次响应毫秒数
    error_code text, -- 标准化错误码
    safe_message varchar(300), -- 脱敏错误摘要
    PRIMARY KEY(occurred_at,trace_id)
) PARTITION BY RANGE(occurred_at);
CREATE INDEX log_by_request ON http_logs(request_id,occurred_at DESC) WHERE request_id IS NOT NULL;
CREATE INDEX log_failures ON http_logs(error_code,occurred_at) WHERE error_code IS NOT NULL;

ALTER TABLE ports ADD UNIQUE(capability_id,direction,role,modality);
CREATE TABLE io_items (
    accepted_at timestamptz NOT NULL, -- 请求受理时间
    request_id uuid NOT NULL, -- 逻辑请求
    item_no integer NOT NULL CHECK(item_no>0), -- 单内唯一的输入或输出件号
    capability_id bigint NOT NULL, -- 绑定请求能力
    direction text NOT NULL, -- 实际输入或输出
    role text NOT NULL, -- 端口用途
    modality text NOT NULL, -- 实际媒体类型，文本仅记录存在性
    PRIMARY KEY(request_id,accepted_at,item_no,modality),
    UNIQUE(request_id,accepted_at,item_no),
    FOREIGN KEY(request_id,accepted_at) REFERENCES requests(id,created_at),
    FOREIGN KEY(request_id,capability_id) REFERENCES requests(id,capability_id),
    FOREIGN KEY(capability_id,direction,role,modality) REFERENCES ports(capability_id,direction,role,modality)
) PARTITION BY RANGE(accepted_at);
CREATE TABLE image_usage (
    accepted_at timestamptz NOT NULL, -- 受理月定位
    request_id uuid NOT NULL, -- 逻辑请求
    item_no integer NOT NULL, -- 一行对应一张图片
    modality text GENERATED ALWAYS AS ('image'::text) STORED, -- 外键强制图片类型
    width_px integer NOT NULL CHECK(width_px>0), -- 实测宽
    height_px integer NOT NULL CHECK(height_px>0), -- 实测高
    quality text, -- 质量档
    resolution text, -- 上游分辨率档
    PRIMARY KEY(request_id,accepted_at,item_no),
    FOREIGN KEY(request_id,accepted_at,item_no,modality) REFERENCES io_items
) PARTITION BY RANGE(accepted_at);
CREATE TABLE audio_usage (
    accepted_at timestamptz NOT NULL, -- 受理月定位
    request_id uuid NOT NULL, -- 逻辑请求
    item_no integer NOT NULL, -- 音频件号
    modality text GENERATED ALWAYS AS ('audio'::text) STORED, -- 外键强制音频类型
    duration_ms bigint CHECK(duration_ms>=0), -- 音频时长，方向见端口
    audio_tokens bigint CHECK(audio_tokens>=0), -- 上游提供的该方向音频计量，无则 NULL
    receipt_ref text, -- 上游计量凭据摘要
    sample_rate_hz integer CHECK(sample_rate_hz>0), -- 采样率
    CHECK(duration_ms IS NOT NULL OR audio_tokens IS NOT NULL),
    CHECK(audio_tokens IS NULL OR (receipt_ref IS NOT NULL AND receipt_ref<>'')),
    PRIMARY KEY(request_id,accepted_at,item_no),
    FOREIGN KEY(request_id,accepted_at,item_no,modality) REFERENCES io_items
) PARTITION BY RANGE(accepted_at);
CREATE TABLE video_usage (
    accepted_at timestamptz NOT NULL, -- 受理月定位
    request_id uuid NOT NULL, -- 逻辑请求
    item_no integer NOT NULL, -- 视频件号
    modality text GENERATED ALWAYS AS ('video'::text) STORED, -- 外键强制视频类型
    duration_ms bigint NOT NULL CHECK(duration_ms>=0), -- 输入或成片实测时长
    generated_ms bigint CHECK(generated_ms>=0), -- 计费生成时长，可与封装时长不同
    width_px integer NOT NULL CHECK(width_px>0), -- 画面宽
    height_px integer NOT NULL CHECK(height_px>0), -- 画面高
    resolution text, -- 计价清晰度
    frame_count bigint CHECK(frame_count>=0), -- 实际帧数，变帧率也记录原数
    PRIMARY KEY(request_id,accepted_at,item_no),
    FOREIGN KEY(request_id,accepted_at,item_no,modality) REFERENCES io_items
) PARTITION BY RANGE(accepted_at);

-- 同一请求每种价目和规格只写最终累计用量，流式水位不得作为独立累计再加一次。
CREATE TABLE bill_lines (
    accepted_at timestamptz NOT NULL, -- 原请求受理时间
    request_id uuid NOT NULL, -- 逻辑请求
    line_no integer NOT NULL CHECK(line_no>0), -- 整单唯一行号
    attempt_id bigint, -- 采购行必填，销售行为空
    tariff_id bigint NOT NULL, -- 已封版价目
    meter text NOT NULL, -- 计量维度
    variant text NOT NULL DEFAULT 'base', -- 规格档，来自受理配置和回执
    quantity bigint NOT NULL CHECK(quantity>=0), -- 最终原始数量，分数单位改用更细粒度
    source text NOT NULL CHECK(source IN ('platform','upstream')), -- 采集方
    evidence_ref text NOT NULL CHECK(btrim(evidence_ref)<>''), -- 已校验回执或测量摘要
    PRIMARY KEY(request_id,accepted_at,line_no),
    UNIQUE NULLS NOT DISTINCT(request_id,accepted_at,attempt_id,meter,variant),
    FOREIGN KEY(request_id,accepted_at) REFERENCES requests(id,created_at),
    FOREIGN KEY(attempt_id,request_id) REFERENCES attempts(id,request_id),
    FOREIGN KEY(tariff_id,meter,variant) REFERENCES rates
) PARTITION BY RANGE(accepted_at);
CREATE VIEW line_amounts AS
 SELECT l.*,t.currency,t.side,r.step,r.unit_price,
        (div(l.quantity::numeric,r.step)+CASE WHEN mod(l.quantity,r.step)=0 THEN 0 ELSE 1 END)*r.unit_price AS amount
 FROM bill_lines l JOIN rates r USING(tariff_id,meter,variant) JOIN tariffs t ON t.id=l.tariff_id;

-- 无默认分区，错月和缺分区显式失败。每月预建、反复调用校验原表的归属及范围。
CREATE FUNCTION prepare_month(m date) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE tbl text; part text; p regclass; lo timestamptz; hi timestamptz;
BEGIN
    IF m IS NULL OR NOT isfinite(m) OR extract(day FROM m)<>1 OR extract(year FROM m) NOT BETWEEN 2000 AND 9999
        THEN RAISE EXCEPTION 'Supply a finite month start'; END IF;
    PERFORM pg_advisory_xact_lock(hashtext('hs_mm.partition'),hashtext(m::text));
    lo:=m; hi:=lo+interval '1 month';
    FOREACH tbl IN ARRAY ARRAY['http_logs','io_items','image_usage','audio_usage','video_usage','bill_lines'] LOOP
        part:=tbl||'_'||to_char(m,'YYYYMM');
        p:=to_regclass('hs_mm.'||part);
        IF p IS NULL THEN
            EXECUTE format('CREATE TABLE hs_mm.%I PARTITION OF hs_mm.%I FOR VALUES FROM (%L) TO (%L)',part,tbl,lo,hi);
        ELSIF NOT EXISTS(SELECT FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid WHERE i.inhrelid=p
            AND i.inhparent=to_regclass('hs_mm.'||tbl) AND NOT i.inhdetachpending
            AND pg_get_expr(c.relpartbound,c.oid)=format('FOR VALUES FROM (%L) TO (%L)',lo,hi))
            THEN RAISE EXCEPTION 'Wrong partition %',part; END IF;
    END LOOP;
END $$;
REVOKE EXECUTE ON FUNCTION prepare_month(date) FROM PUBLIC;
SELECT prepare_month(d::date) FROM generate_series(date_trunc('month',now())-interval '1 month',
      date_trunc('month',now())+interval '2 months',interval '1 month') d;
COMMIT;
