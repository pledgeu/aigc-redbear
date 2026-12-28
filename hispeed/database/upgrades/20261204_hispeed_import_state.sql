-- Apply before the importer fix. Additive; keep this column on code rollback.
BEGIN;
SET LOCAL search_path TO hidata_common,hidata_ai,public;
SELECT set_config('search_path',format('%I,hidata_common,hidata_ai,public',n.nspname),true)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid='open_model_publications'::regclass;
ALTER TABLE open_model_publications ADD COLUMN IF NOT EXISTS supplier_sync_state JSONB NOT NULL DEFAULT '{}';
COMMIT;
