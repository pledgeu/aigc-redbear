-- Additive key ceilings. Existing credentials retain unlimited spending.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL search_path TO hidata_common,hidata_ai,public;
SELECT set_config('search_path',format('%I,hidata_common,hidata_ai,public',n.nspname),true)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid='open_api_keys'::regclass;
CREATE TABLE IF NOT EXISTS open_api_key_budgets (
    id UUID PRIMARY KEY,
    application_id UUID NOT NULL REFERENCES open_applications(id),
    spend_limit_cny NUMERIC(18,2) CHECK(spend_limit_cny>=0.01),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE open_api_keys ADD COLUMN IF NOT EXISTS budget_id UUID REFERENCES open_api_key_budgets(id);
CREATE INDEX IF NOT EXISTS ix_open_keys_budget ON open_api_keys(budget_id);
CREATE INDEX IF NOT EXISTS ix_open_generations_key_budget ON open_generations(key_id);
COMMIT;
