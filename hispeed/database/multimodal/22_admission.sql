-- P1 | 新策略只收窄原鉴权。调用方仍需执行旧 scope、组织、全局和模型额度校验。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
DO $$ BEGIN
    IF obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       THEN RAISE EXCEPTION 'Standalone v1 with P0 required'; END IF;
END $$;

CREATE FUNCTION enforce_family() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE policy key_policies; addr inet; stamp timestamptz; recent bigint; running bigint; today bigint;
BEGIN
    IF NEW.key_id IS NULL THEN RETURN NEW; END IF;
    -- 所有家族策略写入、轮换、停用和受理端应当在插入旧链接前按相同顺序取 owner 锁。
    IF current_setting('transaction_isolation')<>'read committed' THEN RAISE EXCEPTION 'Require READ COMMITTED'; END IF;
    PERFORM FROM users WHERE id=NEW.user_id FOR NO KEY UPDATE;
    SELECT p.* INTO policy FROM open_api_keys k JOIN key_policies p ON p.budget_id=k.budget_id
      WHERE k.id=NEW.key_id FOR SHARE OF p;
    addr:=nullif(current_setting('hs_mm.client_ip',true),'')::inet;
    IF NOT key_permits(NEW.key_id,NEW.application_id,(SELECT publication_id FROM capabilities WHERE id=NEW.capability_id),addr,true)
       THEN RAISE EXCEPTION 'Key permission denied'; END IF;
    IF policy.budget_id IS NULL THEN RETURN NEW; END IF;
    IF num_nonnulls(policy.rpm,policy.concurrent_limit,policy.daily_limit)=0 THEN RETURN NEW; END IF;
    stamp:=clock_timestamp();
    SELECT count(*) FILTER(WHERE t.created_at>stamp-interval '1 minute'),
           count(*) FILTER(WHERE t.status IN ('pending','processing')),
           count(*) FILTER(WHERE t.created_at>=date_trunc('day',stamp,'UTC'))
      INTO recent,running,today
      FROM open_api_keys k JOIN open_generations g ON g.key_id=k.id AND g.application_id=k.application_id
      JOIN generate_tasks t ON t.id=g.task_id
      WHERE k.budget_id=policy.budget_id AND g.id IS DISTINCT FROM NEW.generation_id
        AND (t.status IN ('pending','processing') OR t.created_at>=least(stamp-interval '1 minute',date_trunc('day',stamp,'UTC')));
    IF recent>=policy.rpm OR running>=policy.concurrent_limit OR today>=policy.daily_limit
       THEN RAISE EXCEPTION 'Family quota exhausted'; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER family_gate BEFORE INSERT ON requests FOR EACH ROW EXECUTE FUNCTION enforce_family();

-- 先选可用优先组，再按权重抽取。调用方可将已拒绝、超供应商额度、地域不合规的路由加入排除集。
CREATE FUNCTION pick_route(cap bigint, exclude_ids bigint[] DEFAULT '{}') RETURNS bigint
LANGUAGE sql VOLATILE SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
    SELECT r.id FROM routes r JOIN channels c ON c.id=r.channel_id
        JOIN provider_accounts a ON a.id=c.account_id JOIN ai_providers p ON p.id=a.provider_id
        JOIN channel_health h ON h.channel_id=c.id
    WHERE r.capability_id=cap AND r.enabled AND c.state='enabled' AND a.enabled AND p.status=1
        AND h.state IN ('healthy','degraded') AND NOT (r.id=ANY(exclude_ids))
        AND select_tariff(cap,statement_timestamp(),NULL,r.id) IS NOT NULL
    ORDER BY r.priority,-ln(1-random())/(r.weight * CASE h.state WHEN 'healthy' THEN 1.0 ELSE 0.1 END),r.id LIMIT 1
$$;
REVOKE EXECUTE ON FUNCTION enforce_family(),pick_route(bigint,bigint[]) FROM PUBLIC;
COMMIT;
