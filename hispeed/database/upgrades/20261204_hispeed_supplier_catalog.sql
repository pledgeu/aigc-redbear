-- Additive runtime catalog support; existing publication IDs/tasks are retained.
BEGIN;
SET LOCAL search_path TO hidata_common,hidata_ai,public;
SELECT set_config('search_path',format('%I,hidata_common,hidata_ai,public',n.nspname),true)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid='open_media_connections'::regclass;
ALTER TABLE open_media_connections ADD COLUMN IF NOT EXISTS catalog JSONB NOT NULL DEFAULT '{}';
DO $$ DECLARE item RECORD; BEGIN
 FOR item IN SELECT conname FROM pg_constraint WHERE conrelid='open_media_connections'::regclass AND contype='c'
  AND (conkey = ARRAY[(SELECT attnum FROM pg_attribute WHERE attrelid='open_media_connections'::regclass AND attname='protocol')]::smallint[]
    OR conkey = ARRAY[(SELECT attnum FROM pg_attribute WHERE attrelid='open_media_connections'::regclass AND attname='task_type')]::smallint[])
 LOOP EXECUTE format('ALTER TABLE open_media_connections DROP CONSTRAINT %I',item.conname); END LOOP;
END $$;
ALTER TABLE open_media_connections ADD CONSTRAINT ck_open_media_protocol CHECK(protocol IN ('wavespeed_v3','token6688_v1','token6688_runtime_v1'));
ALTER TABLE open_media_connections ADD CONSTRAINT ck_open_media_task_type CHECK(task_type IN ('text_to_audio','text_to_video','image_to_video','text_to_image','image_to_image','text_to_text','video_to_video'));
COMMIT;
