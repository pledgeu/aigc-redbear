-- Apply after 20261203_open_platform.sql. Existing publications keep their image contract.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace
WHERE base.oid = 'open_applications'::regclass;

ALTER TABLE open_model_publications ADD COLUMN IF NOT EXISTS task_type VARCHAR(32) NOT NULL DEFAULT 'text_to_image';
CREATE TABLE IF NOT EXISTS open_application_files (
    file_id BIGINT PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    application_id UUID NOT NULL REFERENCES open_applications(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_open_files_application ON open_application_files(application_id);
COMMIT;
