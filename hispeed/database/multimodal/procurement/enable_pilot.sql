-- Disposable, network-isolated production restore only. No credentials or network operations.
-- After the exercise discard the clone. Never promote its route-health data or price versions.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL SERIALIZABLE;
SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
SET LOCAL statement_timeout='15s';
SET LOCAL lock_timeout='2s';
DO $$
BEGIN
    IF current_database()<>'hsmm_pilot' OR current_setting('listen_addresses')<>''
       OR inet_client_addr() IS NOT NULL
       OR obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR NOT pg_try_advisory_xact_lock(hashtext('hispeed.multimodal'),hashtext('receipt_pilot_v1'))
    THEN RAISE EXCEPTION 'Requires disposable hsmm_pilot with TCP disabled'; END IF;
    IF EXISTS (SELECT FROM hs_mm.requests) OR EXISTS (SELECT FROM hs_mm.channel_health)
       OR EXISTS (SELECT FROM hs_mm.tariffs WHERE side='cost')
       OR (SELECT count(*) FROM hs_mm.routes)<>2 OR (SELECT count(*) FROM hs_mm.tariffs)<>3
       OR (SELECT count(*) FROM hs_mm.capabilities)<>3
       OR NOT EXISTS (SELECT FROM hs_mm.meters WHERE code='supplier.units'
                      AND unit='native_unit' AND source='upstream')
    THEN RAISE EXCEPTION 'Expected clean pre-pilot configuration'; END IF;
END $$;
\ir _evidence.sql
CREATE TEMP TABLE receipt_checks ON COMMIT DROP AS
    SELECT * FROM jsonb_to_recordset(:'evidence_summary'::jsonb)
         AS v(family text,version int,capability_id bigint,route_id bigint,channel_id bigint,
              cost_source text,cost_cny numeric,receipt_units bigint);
DO $$
DECLARE
    check_row record;
    price bigint;
BEGIN
    FOR check_row IN SELECT * FROM pg_temp.receipt_checks ORDER BY family LOOP
        IF check_row.family='video' THEN
            IF check_row.cost_source<>'estimated' OR check_row.receipt_units IS NOT NULL
               OR hs_mm.pick_route(check_row.capability_id) IS NOT NULL
            THEN RAISE EXCEPTION 'Estimated native video cannot be routed'; END IF;
            CONTINUE;
        END IF;
        IF (check_row.family IN ('audio','image') AND check_row.cost_source='settled'
            AND check_row.receipt_units>0 AND check_row.receipt_units*0.000001=check_row.cost_cny
            AND hs_mm.pick_route(check_row.capability_id) IS NULL) IS NOT TRUE
        THEN RAISE EXCEPTION 'Expected settled unambiguous receipt'; END IF;
        INSERT INTO hs_mm.tariffs(capability_id,side,route_id,currency,starts_at)
        VALUES(check_row.capability_id,'cost',check_row.route_id,'CNY',statement_timestamp())
        RETURNING id INTO price;
        -- Each supplier unit is one micro-CNY of the authenticated final debit, never one task.
        INSERT INTO hs_mm.rates(tariff_id,meter,step,unit_price,required)
        VALUES(price,'supplier.units',1,0.000001,true);
        UPDATE hs_mm.tariffs SET sealed=true WHERE id=price;
        INSERT INTO hs_mm.channel_health(channel_id,state) VALUES(check_row.channel_id,'healthy');
        IF hs_mm.pick_route(check_row.capability_id) IS DISTINCT FROM check_row.route_id
           OR hs_mm.pick_route(check_row.capability_id,ARRAY[check_row.route_id]) IS NOT NULL
           OR hs_mm.select_tariff(check_row.capability_id,statement_timestamp(),NULL,check_row.route_id)
              IS DISTINCT FROM price
        THEN RAISE EXCEPTION 'Route selection mismatch'; END IF;
        INSERT INTO hs_mm.audit_events(source,event,object_type,object_id,channel_id,changes)
        VALUES ('isolated_restore','receipt_pilot_v1','tariff',price::text,check_row.channel_id,
                jsonb_build_object('meter','supplier.units','unit','micro_cny','version',check_row.version,
                                   'route_id',check_row.route_id,'health','simulated','traffic','replay'));
    END LOOP;
END $$;
COMMIT;
