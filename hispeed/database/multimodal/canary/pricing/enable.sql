-- One finite cohort on the standalone database. Run only after the role and execution fences.
\set ON_ERROR_STOP on
BEGIN;
\ir _target.sql
DO $$
DECLARE uid bigint:=current_setting('hs_mm.canary_user')::bigint;
        app uuid:=current_setting('hs_mm.canary_app')::uuid;
        kid uuid:=current_setting('hs_mm.canary_key')::uuid;
BEGIN
    IF NOT pg_try_advisory_xact_lock(hashtext('hispeed.multimodal'),hashtext('internal_live_v1'))
       OR to_regclass('hs_mm.canary_slots') IS NOT NULL
       OR EXISTS(SELECT FROM capabilities WHERE profile IN ('internal_live_v1','internal_fault_v1'))
       OR EXISTS(SELECT FROM channels WHERE code IN ('internal_live_v1','internal_fault_v1'))
       OR NOT EXISTS(SELECT FROM meters WHERE code='supplier.units' AND unit='native_unit' AND source='upstream')
       OR NOT EXISTS(SELECT FROM pg_roles WHERE rolname='hs_login_pilot' AND NOT rolsuper
                     AND pg_has_role(oid,'hs_mm_pilot','USAGE')
                     AND has_column_privilege(oid,'hs_mm.channels','secret_ref','SELECT')
                     AND has_column_privilege(oid,'hs_mm.channels','endpoint','SELECT')
                     AND has_column_privilege(oid,'hidata_common.open_media_connections','base_url','SELECT'))
    THEN RAISE EXCEPTION 'Review previous activation, metering and restricted service roles'; END IF;

    PERFORM FROM users u JOIN open_applications a ON a.owner_id=u.id
        JOIN open_api_keys k ON k.application_id=a.id
        JOIN open_api_key_budgets b ON b.id=k.budget_id AND b.application_id=a.id
        JOIN user_point_accounts w ON w.user_id=u.id
        WHERE u.id=uid AND a.id=app AND k.id=kid AND u.role='user' AND u.status=1 AND k.active
          AND starts_with(u.account,'hsverify_mm_') AND w.balance=46 AND w.frozen_balance=0
          AND b.spend_limit_cny=0.46 FOR UPDATE OF u,a,k,b,w;
    IF NOT FOUND OR EXISTS(SELECT FROM open_generations WHERE application_id=app OR key_id=kid)
       OR EXISTS(SELECT FROM generate_tasks WHERE user_id=uid)
       OR EXISTS(SELECT FROM open_applications WHERE owner_id=uid AND id<>app)
       OR EXISTS(SELECT FROM open_api_keys WHERE application_id=app AND id<>kid)
       OR EXISTS(SELECT FROM open_webhook_configs WHERE application_id=app AND enabled)
    THEN RAISE EXCEPTION 'Use one funded, fresh internal identity with a capped key'; END IF;
END $$;

CREATE TABLE hs_mm.canary_slots (
    slot text PRIMARY KEY CHECK(slot IN ('image','audio','fault')),
    user_id bigint NOT NULL,
    application_id uuid NOT NULL,
    key_id uuid NOT NULL,
    capability_id bigint NOT NULL UNIQUE REFERENCES capabilities,
    route_id bigint NOT NULL UNIQUE,
    channel_id bigint NOT NULL UNIQUE,
    connection_id uuid NOT NULL,
    sale_tariff_id bigint NOT NULL UNIQUE REFERENCES tariffs,
    cost_tariff_id bigint NOT NULL UNIQUE REFERENCES tariffs,
    limit_points integer NOT NULL CHECK(limit_points=CASE slot WHEN 'image' THEN 44 ELSE 2 END),
    enabled boolean NOT NULL DEFAULT true,
    activated_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    expires_at timestamptz NOT NULL DEFAULT transaction_timestamp()+interval '2 hours',
    CHECK(isfinite(activated_at) AND expires_at=activated_at+interval '2 hours'),
    FOREIGN KEY(route_id,capability_id) REFERENCES routes(id,capability_id),
    FOREIGN KEY(route_id,channel_id) REFERENCES routes(id,channel_id)
);
-- Do not introduce any new locks or deletion dependencies on live customer tables.
-- The internal identity is pinned as evidence and rechecked on every admission and attempt.
COMMENT ON TABLE canary_slots IS 'hispeed/internal-canary/v1';
REVOKE ALL ON canary_slots FROM PUBLIC;
GRANT SELECT ON canary_slots TO hs_mm_pilot, hs_mm_observer;
CREATE TRIGGER canary_immutable BEFORE UPDATE ON canary_slots
FOR EACH ROW EXECUTE FUNCTION guard_binding('enabled');
CREATE TRIGGER canary_keep BEFORE DELETE OR TRUNCATE ON canary_slots FOR EACH STATEMENT EXECUTE FUNCTION immutable_row();

DO $$
DECLARE spec record; pin record; cap bigint; channel bigint; route bigint; sale bigint; cost bigint;
        observed timestamptz; ids text;
BEGIN
    FOR spec IN SELECT * FROM (VALUES
       ('image','image','doubao-seedream-5-5','generate','internal_live_v1',44),
       ('audio','audio','doubao-tts-2.0','tts','internal_live_v1',2),
       ('fault','audio','doubao-tts-2.0','tts','internal_fault_v1',2)
    ) x(slot,family,model,operation,profile,points)
    LOOP
        SELECT p.id AS publication_id,m.id AS model_id,m.provider_id,m.code AS model_code,cn.id AS connection_id,
               h.account_id,h.endpoint,h.protocol,h.secret_ref,r.provider_model_id,v.multiplier
          INTO STRICT pin
          FROM open_model_publications p JOIN ai_models m ON m.id=p.model_id
          JOIN ai_providers s ON s.id=m.provider_id
          JOIN open_model_publication_versions rev ON rev.publication_id=p.id AND rev.version=p.active_version
          JOIN open_media_connections cn ON cn.id=p.open_media_connection_id
          JOIN capabilities c ON c.publication_id=p.id AND c.version=rev.version AND c.profile='verify_single_v1'
          JOIN tariffs v ON v.id=select_tariff(c.id,statement_timestamp(),NULL,NULL)
          JOIN routes r ON r.capability_id=c.id AND r.provider_id=s.id
          JOIN channels h ON h.id=r.channel_id
          JOIN provider_accounts pa ON pa.id=h.account_id
          JOIN provider_models pm ON pm.id=r.provider_model_id
         WHERE p.public_id=spec.model AND p.enabled AND p.active_version=6 AND p.task_type='text_to_'||spec.family
           AND rev.model_id=m.id AND rev.open_media_connection_id=cn.id
           AND rev.snapshot->>'model_code'=m.code AND rev.snapshot->'parameters'=p.parameters
           AND rev.snapshot->'defaults'=p.defaults AND v.multiplier=coalesce((rev.snapshot->>'retail_multiplier')::numeric,1.5)
           AND v.multiplier=1.5 AND m.model_type=spec.family AND m.status=1 AND s.status=1 AND s.code='open_media_v1'
           AND c.family=spec.family AND c.operation=spec.operation AND c.execution='async' AND c.sealed AND c.enabled
           AND cn.enabled AND cn.task_type=p.task_type AND cn.protocol='token6688_runtime_v1'
           AND length(cn.encrypted_key)>0 AND r.enabled AND h.state='enabled' AND pa.enabled
           AND h.code=c.profile AND h.revision=6 AND h.endpoint=cn.base_url AND h.protocol=cn.protocol
           AND h.secret_ref='legacy/open_media_connections/'||cn.id
           AND pm.upstream_code=cn.upstream_model AND pm.revision='connection/'||cn.id
           AND pick_route(c.id) IS NULL
         FOR SHARE OF p,m,s,cn,rev,r,h,c,pa,pm;
        -- Last observed successful task with a matching, settled, non-estimated debit.
        SELECT max(b.occurred_at) INTO observed
          FROM provider_balance_calls b JOIN generate_tasks t ON t.task_id=b.task_id
          JOIN open_generations g ON g.task_id=t.id
         WHERE t.model_id=pin.model_id AND g.public_model=spec.model AND t.status='success'
           AND b.status='success' AND b.billable AND NOT b.manual_override AND b.cost_source='settled'
           AND b.provider_request_id=t.provider_task_id AND b.provider_code='open_media_v1'
           AND b.model_code=pin.model_code AND b.cost_cny>0
           AND b.cost_cny=(t.pricing_snapshot#>>'{settlement_result,provider_cost_cny}')::numeric
           AND t.pricing_snapshot#>>'{settlement_result,cost_currency}'='CNY'
           AND t.pricing_snapshot#>>'{settlement_result,cost_source}'='supplier_receipt'
           AND g.snapshot#>>'{release,version}'='6' AND g.snapshot#>>'{release,connection}'=pin.connection_id::text
           AND b.occurred_at BETWEEN clock_timestamp()-interval '24 hours' AND clock_timestamp();
        IF observed IS NULL THEN RAISE EXCEPTION 'No recent verified channel receipt for %',spec.family; END IF;
        INSERT INTO capabilities(publication_id,version,family,operation,profile,execution)
        VALUES(pin.publication_id,6,spec.family,spec.operation,spec.profile,'async') RETURNING id INTO cap;
        INSERT INTO ports(capability_id,direction,role,modality)
        VALUES(cap,'in','prompt','text'),(cap,'out','result',spec.family);
        INSERT INTO channels(provider_id,account_id,code,revision,endpoint,protocol,secret_ref,state)
        VALUES(pin.provider_id,pin.account_id,spec.profile,6,pin.endpoint,pin.protocol,pin.secret_ref,'enabled')
        RETURNING id INTO channel;
        INSERT INTO routes(capability_id,provider_id,channel_id,provider_model_id,enabled)
        VALUES(cap,pin.provider_id,channel,pin.provider_model_id,true) RETURNING id INTO route;
        INSERT INTO tariffs(capability_id,side,currency,multiplier,starts_at,sealed)
        VALUES(cap,'sale','CNY',pin.multiplier,statement_timestamp(),true) RETURNING id INTO sale;
        INSERT INTO tariffs(capability_id,side,route_id,currency,starts_at)
        VALUES(cap,'cost',route,'CNY',statement_timestamp()) RETURNING id INTO cost;
        INSERT INTO rates(tariff_id,meter,step,unit_price,required)
        VALUES(cost,'supplier.units',1,0.000001,true);
        UPDATE tariffs SET sealed=true WHERE id=cost;
        INSERT INTO channel_health(channel_id,state,observed_at) VALUES(channel,'healthy',observed);
        UPDATE capabilities SET enabled=true WHERE id=cap;
        INSERT INTO canary_slots(slot,user_id,application_id,key_id,capability_id,route_id,channel_id,
                                 connection_id,sale_tariff_id,cost_tariff_id,limit_points)
        VALUES(spec.slot,current_setting('hs_mm.canary_user')::bigint,current_setting('hs_mm.canary_app')::uuid,
               current_setting('hs_mm.canary_key')::uuid,cap,route,channel,pin.connection_id,sale,cost,spec.points);
        INSERT INTO audit_events(source,event,object_type,object_id,channel_id,changes)
        VALUES('migration','canary_enable','capability',cap::text,channel,
               jsonb_build_object('slot',spec.slot,'cap_points',spec.points,'sale',sale,'cost',cost,
                                  'version',6,'meter','micro_cny','health_evidence',observed,
                                  'allow_submit',spec.slot<>'fault','expires_at',now()+interval '2 hours'));
    END LOOP;
    SELECT string_agg(capability_id::text,',' ORDER BY slot) INTO ids FROM canary_slots;
    -- These partial indexes apply only to this batch; the original paths retain their own quotas.
    EXECUTE format('CREATE UNIQUE INDEX canary_request_once ON hs_mm.requests(capability_id)
                    WHERE capability_id IN (%s)',ids);
    EXECUTE format('CREATE UNIQUE INDEX canary_attempt_once ON hs_mm.attempts(capability_id)
                    WHERE capability_id IN (%s)',ids);
END $$;
\ir _gates.sql
\ir _identity.sql
\ir _check.sql
COMMIT;
