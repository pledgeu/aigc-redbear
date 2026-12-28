-- Optional standalone v1 indexes. Use psql -X -f in a fresh session, without -1.
-- Record pre-existing indexes. Concurrent builds may leave an INVALID index
-- on interruption. Inspect it, drop only the failed build and then rerun.
\set ON_ERROR_STOP on
SET search_path = pg_catalog, pg_temp;
SET lock_timeout = '5s';
SET statement_timeout = '30min';
DO $guard$
BEGIN
    IF to_regclass('public.hispeed_schema_version') IS NULL THEN
        RAISE EXCEPTION 'Standalone HiSpeed schema marker required';
    END IF;
    IF (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
        OR to_regclass('hidata_common.generate_tasks') IS NULL THEN
        RAISE EXCEPTION 'Expected standalone HiSpeed schema v1';
    END IF;
END;
$guard$;

-- A name collision (including a failed concurrent build) must never count
-- as a successful upgrade. Check the definitions before and after creation.
CREATE FUNCTION pg_temp.check_capacity_indexes(require_both boolean) RETURNS void
LANGUAGE plpgsql AS $check$
DECLARE
    item text;
    expected text;
    existing regclass;
BEGIN
    FOR item, expected IN VALUES
        ('ix_hispeed_task_created', '(created_at) INCLUDE (id)'),
        ('ix_hispeed_task_finished', '(finished_at) WHERE (finished_at IS NOT NULL)')
    LOOP
        existing := to_regclass('hidata_common.' || item);
        IF existing IS NULL AND NOT require_both THEN CONTINUE; END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_index WHERE indexrelid = existing AND indisvalid AND indisready
                AND pg_get_indexdef(indexrelid) =
                    'CREATE INDEX ' || item || ' ON hidata_common.generate_tasks USING btree ' || expected
        ) THEN
            RAISE EXCEPTION 'Missing, invalid or conflicting capacity index: %', item;
        END IF;
    END LOOP;
END;
$check$;
SELECT pg_temp.check_capacity_indexes(false);

-- The existing status-leading dispatch index covers long-lived active tasks.
-- created_at is the task acceptance window, independent of link creation.
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_hispeed_task_created
    ON hidata_common.generate_tasks (created_at) INCLUDE (id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_hispeed_task_finished
    ON hidata_common.generate_tasks (finished_at) WHERE finished_at IS NOT NULL;
SELECT pg_temp.check_capacity_indexes(true);
DROP FUNCTION pg_temp.check_capacity_indexes(boolean);

-- Optional rollback, only for indexes added by this run in the verified standalone database:
-- DROP INDEX CONCURRENTLY hidata_common.ix_hispeed_task_finished;
-- DROP INDEX CONCURRENTLY hidata_common.ix_hispeed_task_created;
