-- Apply after 20261203_open_platform_media.sql, before rolling out Common or its worker.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace
WHERE base.oid = 'open_applications'::regclass;

CREATE TABLE IF NOT EXISTS open_webhook_configs (
    id BIGSERIAL PRIMARY KEY,
    application_id UUID NOT NULL REFERENCES open_applications(id),
    version INTEGER NOT NULL CHECK (version > 0),
    url VARCHAR(2048) NOT NULL, enabled BOOLEAN NOT NULL, encrypted_key TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_open_webhook_cfg_version UNIQUE (application_id, version)
);
CREATE TABLE IF NOT EXISTS open_webhook_deliveries (
    id UUID PRIMARY KEY, generation_id UUID NOT NULL UNIQUE REFERENCES open_generations(id),
    config_id BIGINT NOT NULL REFERENCES open_webhook_configs(id),
    status VARCHAR(16) NOT NULL DEFAULT 'awaiting', event_type VARCHAR(32) NOT NULL DEFAULT '', payload TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0, cycle_attempts INTEGER NOT NULL DEFAULT 0, manual_retries INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ, lease_token UUID, lease_until TIMESTAMPTZ,
    http_status SMALLINT, last_error VARCHAR(64) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), delivered_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_open_hook_config ON open_webhook_deliveries(config_id);
CREATE INDEX IF NOT EXISTS ix_open_hook_due ON open_webhook_deliveries(status, next_attempt_at);
CREATE INDEX IF NOT EXISTS ix_open_hook_lease ON open_webhook_deliveries(status, lease_until);
COMMIT;
