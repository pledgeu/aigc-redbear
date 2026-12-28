DO $$
BEGIN
    IF obj_description('hs_mm.canary_slots'::regclass,'pg_class') IS DISTINCT FROM 'hispeed/internal-canary/v1'
       OR (SELECT count(*) FROM canary_slots WHERE user_id=current_setting('hs_mm.canary_user')::bigint
           AND application_id=current_setting('hs_mm.canary_app')::uuid
           AND key_id=current_setting('hs_mm.canary_key')::uuid)<>3
    THEN RAISE EXCEPTION 'Mismatched canary activation'; END IF;
END $$;
