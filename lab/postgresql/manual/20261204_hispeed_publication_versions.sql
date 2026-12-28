-- Apply after the existing HiSpeed publication and media connection migrations.
BEGIN;
SET LOCAL search_path TO hidata_common, hidata_ai, public;
SELECT set_config('search_path', format('%I, hidata_common, hidata_ai, public', ns.nspname), true)
FROM pg_class base JOIN pg_namespace ns ON ns.oid = base.relnamespace
WHERE base.oid = 'open_model_publications'::regclass;
ALTER TABLE open_model_publications ADD COLUMN IF NOT EXISTS active_version INTEGER NOT NULL DEFAULT 1 CHECK(active_version > 0);
ALTER TABLE open_model_publications ADD COLUMN IF NOT EXISTS input_schema JSONB NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS open_model_publication_versions (
    id BIGSERIAL PRIMARY KEY,
    publication_id BIGINT NOT NULL REFERENCES open_model_publications(id),
    model_id BIGINT NOT NULL REFERENCES ai_models(id),
    open_image_connection_id UUID REFERENCES open_image_connections(id),
    open_media_connection_id UUID REFERENCES open_media_connections(id),
    version INTEGER NOT NULL CHECK(version > 0),
    snapshot JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_open_publication_version UNIQUE(publication_id, version)
);
INSERT INTO open_model_publication_versions(publication_id, model_id, open_image_connection_id, open_media_connection_id, version, snapshot)
SELECT p.id, p.model_id, p.open_image_connection_id, p.open_media_connection_id, p.active_version,
       jsonb_build_object('model_id', p.model_id, 'model_code', m.code, 'task_type', p.task_type,
         'open_image_connection_id', p.open_image_connection_id, 'open_media_connection_id', p.open_media_connection_id,
         'display_name', p.display_name, 'description', p.description, 'defaults', p.defaults,
         'parameters', p.parameters, 'input_schema', p.input_schema, 'pricing_config', m.pricing_config)
FROM open_model_publications p JOIN ai_models m ON m.id = p.model_id
ON CONFLICT(publication_id, version) DO NOTHING;
CREATE OR REPLACE FUNCTION hispeed_immutable_publication_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Published model versions are immutable';
END $$;
DROP TRIGGER IF EXISTS trg_hispeed_immutable_publication_version ON open_model_publication_versions;
CREATE TRIGGER trg_hispeed_immutable_publication_version
BEFORE UPDATE OR DELETE ON open_model_publication_versions
FOR EACH ROW EXECUTE FUNCTION hispeed_immutable_publication_version();
COMMIT;
