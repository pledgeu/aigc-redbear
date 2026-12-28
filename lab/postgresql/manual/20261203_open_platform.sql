-- Run after the open image connections migration. No models or keys are enabled here.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
-- Put the new common tables alongside users in both supported database layouts.
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace
WHERE base.oid = 'users'::regclass;

CREATE TABLE IF NOT EXISTS open_applications (
    id UUID PRIMARY KEY,
    owner_id BIGINT NOT NULL REFERENCES users(id),
    name VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_open_apps_owner ON open_applications(owner_id);

CREATE TABLE IF NOT EXISTS open_api_keys (
    id UUID PRIMARY KEY,
    application_id UUID NOT NULL REFERENCES open_applications(id),
    name VARCHAR(100) NOT NULL, prefix VARCHAR(24) NOT NULL,
    digest VARCHAR(64) NOT NULL UNIQUE, active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), last_used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_open_keys_app ON open_api_keys(application_id);

CREATE TABLE IF NOT EXISTS open_model_publications (
    id BIGSERIAL PRIMARY KEY,
    public_id VARCHAR(100) NOT NULL UNIQUE, model_id BIGINT NOT NULL REFERENCES ai_models(id),
    open_image_connection_id UUID REFERENCES open_image_connections(id), display_name VARCHAR(100) NOT NULL, description TEXT NOT NULL DEFAULT '',
    defaults JSONB NOT NULL DEFAULT '{}'::jsonb, parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_open_publication_model ON open_model_publications(model_id);

CREATE TABLE IF NOT EXISTS open_generations (
    id UUID PRIMARY KEY,
    application_id UUID NOT NULL REFERENCES open_applications(id), key_id UUID REFERENCES open_api_keys(id),
    task_id BIGINT UNIQUE REFERENCES generate_tasks(id), public_model VARCHAR(100) NOT NULL,
    source VARCHAR(16) NOT NULL CHECK (source IN ('api', 'playground')),
    idempotency_digest VARCHAR(64) NOT NULL, request_hash VARCHAR(64) NOT NULL,
    snapshot JSONB NOT NULL DEFAULT '{}'::jsonb, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_open_gen_app_idempotency UNIQUE (application_id, idempotency_digest)
);
CREATE INDEX IF NOT EXISTS ix_open_gen_app_created ON open_generations(application_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_open_gen_key ON open_generations(key_id);
COMMIT;
