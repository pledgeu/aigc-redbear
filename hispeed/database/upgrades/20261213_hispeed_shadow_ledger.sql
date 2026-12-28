-- Optional, standalone development v1 only. Capture future postings atomically.
-- Install in a maintenance window. No backfill and no changes to existing balances.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';
DO $guard$
BEGIN
    IF to_regclass('public.hispeed_schema_version') IS NULL THEN
        RAISE EXCEPTION 'Standalone HiSpeed schema marker required';
    END IF;
    IF (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1] THEN
        RAISE EXCEPTION 'Expected standalone HiSpeed schema v1';
    END IF;
    IF to_regclass('hidata_common.hispeed_shadow_postings') IS NOT NULL AND
        obj_description(to_regclass('hidata_common.hispeed_shadow_postings'), 'pg_class')
            IS DISTINCT FROM 'hispeed-standalone-shadow-v1' THEN
        RAISE EXCEPTION 'Unknown shadow ledger schema';
    END IF;
END;
$guard$;
LOCK TABLE hidata_common.user_point_accounts, hidata_common.point_transactions IN SHARE ROW EXCLUSIVE MODE;

CREATE TABLE IF NOT EXISTS hidata_common.hispeed_shadow_postings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recorded_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    db_transaction xid8 NOT NULL DEFAULT pg_current_xact_id(),
    user_id bigint NOT NULL,
    stream text NOT NULL CHECK (stream IN ('wallet', 'ledger')),
    source_id bigint NOT NULL,
    operation text NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    delta_available numeric(21, 0) NOT NULL,
    delta_frozen numeric(21, 0) NOT NULL,
    balance_after bigint,
    frozen_after bigint,
    entry_kind text,
    related_type text,
    related_id bigint,
    facts jsonb NOT NULL DEFAULT '{}'::jsonb
);
COMMENT ON TABLE hidata_common.hispeed_shadow_postings IS 'hispeed-standalone-shadow-v1';
REVOKE ALL ON TABLE hidata_common.hispeed_shadow_postings FROM PUBLIC;
CREATE INDEX IF NOT EXISTS ix_hispeed_shadow_day ON hidata_common.hispeed_shadow_postings (recorded_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_hispeed_shadow_origin
    ON hidata_common.hispeed_shadow_postings (stream, source_id) WHERE operation = 'INSERT';

-- The table and trigger functions belong to the migration owner. Applications
-- need no direct journal write permissions. Reject accidental owner DML too.
CREATE OR REPLACE FUNCTION hidata_common.hispeed_protect_shadow() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $body$
BEGIN
    IF TG_OP = 'INSERT' AND pg_trigger_depth() >= 2 THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Shadow postings are append-only via source triggers';
END;
$body$;
CREATE OR REPLACE TRIGGER hispeed_shadow_rows BEFORE INSERT OR UPDATE OR DELETE
    ON hidata_common.hispeed_shadow_postings FOR EACH ROW EXECUTE FUNCTION hidata_common.hispeed_protect_shadow();
CREATE OR REPLACE TRIGGER hispeed_shadow_truncate BEFORE TRUNCATE
    ON hidata_common.hispeed_shadow_postings EXECUTE FUNCTION hidata_common.hispeed_protect_shadow();

CREATE OR REPLACE FUNCTION hidata_common.hispeed_capture_wallet() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $body$
BEGIN
    IF TG_OP = 'UPDATE' AND ROW(NEW.balance, NEW.frozen_balance, NEW.user_id)
         IS NOT DISTINCT FROM ROW(OLD.balance, OLD.frozen_balance, OLD.user_id) THEN
        RETURN NULL;
    END IF;
    INSERT INTO hidata_common.hispeed_shadow_postings (
        user_id, stream, source_id, operation, delta_available, delta_frozen, balance_after, frozen_after
    ) VALUES (
        COALESCE(NEW.user_id, OLD.user_id), 'wallet', COALESCE(NEW.id, OLD.id), TG_OP,
        COALESCE(NEW.balance, 0)::numeric - COALESCE(OLD.balance, 0),
        COALESCE(NEW.frozen_balance, 0)::numeric - COALESCE(OLD.frozen_balance, 0),
        NEW.balance, NEW.frozen_balance
    );
    RETURN NULL;
END;
$body$;

CREATE OR REPLACE FUNCTION hidata_common.hispeed_capture_entry() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $body$
DECLARE
    src hidata_common.point_transactions%ROWTYPE;
    safe_facts jsonb;
BEGIN
    IF TG_OP = 'DELETE' THEN src := OLD; ELSE src := NEW; END IF;
    -- No free text, URLs, payment numbers or callback payloads in this projection.
    SELECT COALESCE(jsonb_object_agg(key, value), '{}'::jsonb) INTO safe_facts
    FROM jsonb_each(CASE WHEN jsonb_typeof(src.metadata) = 'object' THEN src.metadata ELSE '{}'::jsonb END)
    WHERE (key IN ('quoted_point','charged_point','calculated_point','lot_remaining','lot_id',
                   'reservation_id','package_base_points','package_bonus_points','untagged_points')
           AND jsonb_typeof(value) = 'number')
       OR (key = 'status' AND value IN ('"frozen"', '"settled"', '"refunded"'));
    INSERT INTO hidata_common.hispeed_shadow_postings (
        user_id, stream, source_id, operation, delta_available, delta_frozen, balance_after,
        entry_kind, related_type, related_id, facts
    ) VALUES (
        src.user_id, 'ledger', src.id, TG_OP,
        COALESCE(NEW.change_amount, 0)::numeric - COALESCE(OLD.change_amount, 0), 0, NEW.balance_after,
        src.transaction_type, src.related_type, src.related_id, safe_facts
    );
    RETURN NULL;
END;
$body$;
REVOKE ALL ON FUNCTION hidata_common.hispeed_capture_wallet() FROM PUBLIC;
REVOKE ALL ON FUNCTION hidata_common.hispeed_capture_entry() FROM PUBLIC;
CREATE OR REPLACE TRIGGER hispeed_wallet_journal AFTER INSERT OR UPDATE OR DELETE
    ON hidata_common.user_point_accounts FOR EACH ROW EXECUTE FUNCTION hidata_common.hispeed_capture_wallet();
CREATE OR REPLACE TRIGGER hispeed_entry_journal AFTER INSERT OR UPDATE OR DELETE
    ON hidata_common.point_transactions FOR EACH ROW EXECUTE FUNCTION hidata_common.hispeed_capture_entry();
COMMIT;
