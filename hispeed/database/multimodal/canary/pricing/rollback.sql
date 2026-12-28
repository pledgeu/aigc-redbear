-- Before the first GT only. Preserve immutable pricing, capability, audit and access-denial records.
\set ON_ERROR_STOP on
BEGIN;
\ir _target.sql
\ir _identity.sql
\ir _close.sql
DO $$
BEGIN
    IF EXISTS(SELECT FROM requests JOIN canary_slots USING(capability_id))
        OR EXISTS(SELECT FROM attempts JOIN canary_slots USING(capability_id))
    THEN RAISE EXCEPTION 'Already admitted. Use disable.sql and drain'; END IF;
END $$;
REVOKE SELECT ON canary_slots FROM hs_mm_pilot,hs_mm_observer;
COMMIT;
