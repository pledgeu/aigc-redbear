-- Immutable connection versions. Disabling a version never deletes its credentials.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace
WHERE base.oid = 'users'::regclass;

CREATE TABLE IF NOT EXISTS open_image_connections (
    id UUID PRIMARY KEY,
    label VARCHAR(120) NOT NULL,
    protocol VARCHAR(32) NOT NULL CHECK (protocol = 'openai_images_v1'),
    base_url VARCHAR(1024) NOT NULL,
    upstream_model VARCHAR(180) NOT NULL,
    secret_ref VARCHAR(128) NOT NULL DEFAULT '',
    encrypted_key TEXT NOT NULL DEFAULT '',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_open_image_one_credential CHECK ((secret_ref <> '') <> (encrypted_key <> ''))
);
COMMIT;
