-- Apply after 20261203_open_platform_media_connections.sql. Preserve the runtime
-- protocol even when reapplying after the supplier catalog migration.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace WHERE base.oid = 'open_media_connections'::regclass;
ALTER TABLE open_media_connections ADD COLUMN IF NOT EXISTS lane_id VARCHAR(160) NOT NULL DEFAULT '';
DO $$
DECLARE current_constraint RECORD;
BEGIN
  FOR current_constraint IN
    SELECT conname FROM pg_constraint
    WHERE conrelid = 'open_media_connections'::regclass AND contype = 'c'
      AND conkey = ARRAY[(SELECT attnum FROM pg_attribute
                         WHERE attrelid = 'open_media_connections'::regclass AND attname = 'protocol')]::smallint[]
  LOOP
    EXECUTE format('ALTER TABLE open_media_connections DROP CONSTRAINT %I', current_constraint.conname);
  END LOOP;
END $$;
ALTER TABLE open_media_connections ADD CONSTRAINT ck_open_media_protocol
  CHECK(protocol IN ('wavespeed_v3', 'token6688_v1', 'token6688_runtime_v1'));
COMMIT;
