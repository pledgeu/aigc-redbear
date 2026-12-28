-- Only new admissions and first provider sends take this gate. Polling, settlement and reversal can drain.
CREATE FUNCTION hs_mm.canary_admission() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE bound canary_slots; model_name text;
BEGIN
    IF current_user<>'hs_login_pilot' OR NOT pg_has_role(current_user,'hs_mm_pilot','USAGE')
       OR current_setting('transaction_isolation')<>'read committed'
       OR NOT pg_try_advisory_xact_lock_shared(hashtext('hispeed.multimodal'),hashtext('internal_live_v1'))
    THEN RAISE EXCEPTION 'Unauthorized or changing canary' USING ERRCODE='42501'; END IF;
    SELECT * INTO STRICT bound FROM canary_slots WHERE capability_id=NEW.capability_id;
    IF NOT bound.enabled OR clock_timestamp()>=bound.expires_at
    THEN RAISE EXCEPTION 'Canary closed' USING ERRCODE='42501'; END IF;
    model_name:=CASE bound.slot WHEN 'image' THEN 'doubao-seedream-5-5' ELSE 'doubao-tts-2.0' END;
    IF NOT EXISTS (
        SELECT FROM capabilities c JOIN open_model_publications p ON p.id=c.publication_id
        JOIN open_model_publication_versions rev ON rev.publication_id=p.id AND rev.version=c.version
        JOIN ai_models m ON m.id=p.model_id JOIN ai_providers s ON s.id=m.provider_id
        JOIN open_media_connections cn ON cn.id=p.open_media_connection_id
        JOIN routes r ON r.id=bound.route_id AND r.capability_id=c.id AND r.provider_id=s.id
        JOIN channels h ON h.id=r.channel_id
        JOIN provider_models pm ON pm.id=r.provider_model_id
        JOIN channel_health health ON health.channel_id=h.id
        JOIN open_applications app ON app.id=bound.application_id AND app.owner_id=bound.user_id
        JOIN users u ON u.id=app.owner_id JOIN open_api_keys k ON k.id=bound.key_id AND k.application_id=app.id
        JOIN open_api_key_budgets b ON b.id=k.budget_id AND b.application_id=app.id
        WHERE c.id=bound.capability_id AND p.public_id=model_name AND p.enabled AND c.enabled
          AND c.version=p.active_version AND c.version=6 AND rev.model_id=m.id
          AND rev.open_media_connection_id=cn.id AND cn.id=bound.connection_id
          AND rev.snapshot->>'model_code'=m.code AND rev.snapshot->'parameters'=p.parameters
          AND rev.snapshot->'defaults'=p.defaults AND coalesce((rev.snapshot->>'retail_multiplier')::numeric,1.5)=1.5
          AND m.status=1 AND s.status=1 AND s.code='open_media_v1' AND cn.enabled
          AND cn.task_type=p.task_type AND cn.protocol='token6688_runtime_v1'
          AND h.id=bound.channel_id AND h.code=c.profile AND h.revision=c.version
          AND h.endpoint=cn.base_url AND h.protocol=cn.protocol
          AND h.secret_ref='legacy/open_media_connections/'||cn.id AND pm.upstream_code=cn.upstream_model
          AND health.state='healthy' AND health.observed_at BETWEEN clock_timestamp()-interval '24 hours' AND clock_timestamp()
          AND pick_route(c.id)=r.id AND pick_route(c.id,ARRAY[r.id]) IS NULL
          AND bound.sale_tariff_id=select_tariff(c.id,clock_timestamp(),NULL,NULL)
          AND bound.cost_tariff_id=select_tariff(c.id,clock_timestamp(),NULL,r.id)
          AND u.role='user' AND u.status=1 AND starts_with(u.account,'hsverify_mm_')
          AND k.active AND b.spend_limit_cny=0.46
          AND NOT EXISTS(SELECT FROM open_webhook_configs WHERE application_id=app.id AND enabled)
    ) THEN RAISE EXCEPTION 'Canary authorization, channel or release changed' USING ERRCODE='42501'; END IF;
    IF TG_TABLE_NAME='requests' THEN
        IF NEW.generation_id IS DISTINCT FROM NEW.id
           OR ROW(NEW.user_id,NEW.application_id,NEW.key_id,NEW.sale_tariff_id)
               IS DISTINCT FROM ROW(bound.user_id,bound.application_id,bound.key_id,bound.sale_tariff_id)
           OR NEW.point_value_cny<>0.01 OR NEW.max_points IS NULL OR NEW.max_points NOT BETWEEN 1 AND bound.limit_points
           OR NOT EXISTS (
             SELECT FROM open_generations g JOIN generate_tasks t ON t.id=g.task_id
             WHERE g.id=NEW.id AND g.source='api' AND g.public_model=model_name AND g.key_id=bound.key_id
               AND g.application_id=bound.application_id AND t.status='pending' AND t.user_id=bound.user_id
               AND t.provider_task_id IS NULL AND t.input_files='[]'::jsonb
               AND t.task_type=CASE bound.slot WHEN 'image' THEN 'text_to_image' ELSE 'text_to_audio' END
               AND t.quoted_point BETWEEN 1 AND NEW.max_points AND t.cost_point=0
               AND t.pricing_snapshot#>>'{hs_mm,capability}'=bound.capability_id::text
               AND t.pricing_snapshot#>>'{hs_mm,tariff}'=bound.sale_tariff_id::text
               AND (t.pricing_snapshot#>>'{commercial,sale,multiplier}')::numeric=1.5
               AND t.pricing_snapshot#>'{commercial,require_cost_receipt}'='true'::jsonb
           )
        THEN RAISE EXCEPTION 'Canary owner, price or order mismatch' USING ERRCODE='42501'; END IF;
    ELSE
        IF bound.slot='fault' OR NEW.attempt_no<>1
           OR ROW(NEW.route_id,NEW.channel_id,NEW.cost_tariff_id)
               IS DISTINCT FROM ROW(bound.route_id,bound.channel_id,bound.cost_tariff_id)
           OR NOT EXISTS (
             SELECT FROM requests q JOIN reservations r ON r.request_id=q.id
             JOIN task_control ctrl ON ctrl.task_id=r.task_id JOIN generate_tasks t ON t.id=r.task_id
             JOIN open_generations g ON g.id=q.generation_id AND g.task_id=t.id
             WHERE q.id=NEW.request_id AND q.capability_id=bound.capability_id AND q.key_id=bound.key_id
               AND q.application_id=bound.application_id AND q.user_id=bound.user_id
               AND g.key_id=q.key_id AND g.application_id=q.application_id AND g.public_model=model_name
               AND t.user_id=q.user_id AND t.status='pending' AND t.provider_task_id IS NULL
               AND t.quoted_point=r.quoted_points AND r.quoted_points BETWEEN 1 AND bound.limit_points
               AND t.pricing_snapshot#>>'{hs_mm,capability}'=bound.capability_id::text
               AND r.state='held' AND ctrl.step='submit' AND ctrl.lease_token IS NULL
           )
        THEN RAISE EXCEPTION 'Forbidden canary dispatch' USING ERRCODE='42501'; END IF;
    END IF;
    RETURN NEW;
END $$;
REVOKE EXECUTE ON FUNCTION canary_admission() FROM PUBLIC;
DO $$
DECLARE ids text;
BEGIN
    SELECT string_agg(capability_id::text,',' ORDER BY slot) INTO ids FROM canary_slots;
    EXECUTE format('CREATE TRIGGER canary_gate BEFORE INSERT ON hs_mm.requests
       FOR EACH ROW WHEN (NEW.capability_id IN (%s)) EXECUTE FUNCTION hs_mm.canary_admission()',ids);
    EXECUTE format('CREATE TRIGGER canary_gate BEFORE INSERT ON hs_mm.attempts
       FOR EACH ROW WHEN (NEW.capability_id IN (%s)) EXECUTE FUNCTION hs_mm.canary_admission()',ids);
END $$;
