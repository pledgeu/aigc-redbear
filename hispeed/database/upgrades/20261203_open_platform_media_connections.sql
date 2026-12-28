-- Apply after the existing open-platform + media + webhook migrations.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace WHERE base.oid = 'open_model_publications'::regclass;
CREATE TABLE IF NOT EXISTS open_media_connections (
 id UUID PRIMARY KEY, label VARCHAR(120) NOT NULL, protocol VARCHAR(32) NOT NULL DEFAULT 'wavespeed_v3',
 task_type VARCHAR(32) NOT NULL CHECK(task_type IN ('text_to_audio','text_to_video','image_to_video')),
 base_url VARCHAR(1024) NOT NULL, upstream_model VARCHAR(180) NOT NULL,
 prompt_field VARCHAR(64) NOT NULL DEFAULT 'prompt', image_field VARCHAR(64) NOT NULL DEFAULT 'image',
 parameter_map JSONB NOT NULL DEFAULT '{}', secret_ref VARCHAR(128) NOT NULL DEFAULT '', encrypted_key TEXT NOT NULL DEFAULT '',
 enabled BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 CHECK(protocol = 'wavespeed_v3'), CHECK((secret_ref = '') <> (encrypted_key = ''))
);
ALTER TABLE open_model_publications ADD COLUMN IF NOT EXISTS open_media_connection_id UUID REFERENCES open_media_connections(id);
CREATE INDEX IF NOT EXISTS ix_open_publication_media ON open_model_publications(open_media_connection_id);
COMMIT;
