DO $$
BEGIN
    IF NOT pg_try_advisory_xact_lock(hashtext('hispeed.multimodal'),hashtext('internal_live_v1'))
    THEN RAISE EXCEPTION 'Wait for the current canary transaction'; END IF;
    IF EXISTS(SELECT FROM routes r JOIN canary_slots s USING(channel_id) WHERE r.id<>s.route_id)
    THEN RAISE EXCEPTION 'Unexpected shared channel'; END IF;
    WITH stopped AS (
        UPDATE canary_slots SET enabled=false WHERE enabled RETURNING *
    )
    INSERT INTO audit_events(source,event,object_type,object_id,channel_id,changes)
    SELECT 'migration','canary_disable','capability',capability_id::text,channel_id,
           jsonb_build_object('slot',slot,'pending_receipts','drain') FROM stopped;
    UPDATE routes SET enabled=false WHERE enabled AND id IN (SELECT route_id FROM canary_slots);
    UPDATE channels SET state='disabled' WHERE state<>'disabled' AND id IN (SELECT channel_id FROM canary_slots);
    UPDATE capabilities SET enabled=false WHERE enabled AND id IN (SELECT capability_id FROM canary_slots);
END $$;
