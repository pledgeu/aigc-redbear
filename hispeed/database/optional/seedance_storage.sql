-- psql -X -v ON_ERROR_STOP=1 -v file_schema=public -f seedance_storage.sql
-- For the shared domain layout use file_schema=hidata_common. One layout per DB.
-- Run once in a maintenance window as the files owner. Any error rolls back.
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE :"file_schema".files IN SHARE ROW EXCLUSIVE MODE;
CREATE SCHEMA hispeed_capacity;
REVOKE ALL ON SCHEMA hispeed_capacity FROM PUBLIC;

CREATE TABLE hispeed_capacity.storage_bytes (
    user_id bigint PRIMARY KEY,
    used_bytes bigint NOT NULL CHECK (used_bytes >= 0)
);
-- Optional, finite account-wide extension. Do not put keys or personal data here.
CREATE TABLE hispeed_capacity.allocations (
    user_id bigint PRIMARY KEY REFERENCES :"file_schema".users(id) ON DELETE CASCADE,
    limit_gib integer NOT NULL CHECK (limit_gib BETWEEN 1 AND 1048576),
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at)),
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO hispeed_capacity.storage_bytes
SELECT user_id, sum(file_size)
FROM :"file_schema".files
WHERE user_id IS NOT NULL AND status IN (0, 1) AND file_size > 0
GROUP BY user_id;

CREATE FUNCTION hispeed_capacity.track_bytes() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    before_bytes bigint := 0;
    after_bytes bigint := 0;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        DELETE FROM hispeed_capacity.storage_bytes;
        RETURN NULL;
    END IF;
    IF TG_OP <> 'INSERT' AND OLD.user_id IS NOT NULL AND OLD.status IN (0, 1) AND OLD.file_size > 0 THEN
        before_bytes := OLD.file_size;
    END IF;
    IF TG_OP <> 'DELETE' AND NEW.user_id IS NOT NULL AND NEW.status IN (0, 1) AND NEW.file_size > 0 THEN
        after_bytes := NEW.file_size;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.user_id = NEW.user_id THEN
        IF before_bytes = after_bytes THEN
            RETURN NULL;
        END IF;
        IF after_bytes > before_bytes THEN
            after_bytes := after_bytes - before_bytes;
            before_bytes := 0;
        ELSE
            before_bytes := before_bytes - after_bytes;
            after_bytes := 0;
        END IF;
    END IF;
    IF before_bytes > 0 THEN
        UPDATE hispeed_capacity.storage_bytes SET used_bytes = used_bytes - before_bytes
        WHERE user_id = OLD.user_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Missing storage counter, reconcile before continuing';
        END IF;
    END IF;
    IF after_bytes > 0 THEN
        INSERT INTO hispeed_capacity.storage_bytes AS totals (user_id, used_bytes)
        VALUES (NEW.user_id, after_bytes)
        ON CONFLICT (user_id) DO UPDATE SET used_bytes = totals.used_bytes + excluded.used_bytes;
    END IF;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION hispeed_capacity.track_bytes() FROM PUBLIC;
CREATE TRIGGER hs_storage_change AFTER INSERT OR UPDATE OR DELETE ON :"file_schema".files
    FOR EACH ROW EXECUTE FUNCTION hispeed_capacity.track_bytes();
CREATE TRIGGER hs_storage_reset AFTER TRUNCATE ON :"file_schema".files
    FOR EACH STATEMENT EXECUTE FUNCTION hispeed_capacity.track_bytes();
COMMIT;
