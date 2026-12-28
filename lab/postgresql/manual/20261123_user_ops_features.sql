-- Run with the same search_path as the application (domains or legacy layout).
-- The ticket table follows the users table; existing tickets are preserved.
DO $$
DECLARE
    app_schema TEXT;
BEGIN
    SELECT n.nspname INTO app_schema
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE c.oid = COALESCE(to_regclass('users'), to_regclass('hidata_common.users'));
    IF app_schema IS NULL THEN
        RAISE EXCEPTION 'users table not found; set the application search_path before migration';
    END IF;
    EXECUTE format('CREATE TABLE IF NOT EXISTS %I.support_tickets (
        id BIGSERIAL PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES %I.users(id) ON DELETE CASCADE,
        subject VARCHAR(160) NOT NULL,
        description TEXT NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT ''open'',
        priority VARCHAR(20) NOT NULL DEFAULT ''normal'',
        reply TEXT,
        metadata JSONB NOT NULL DEFAULT ''{}''::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        resolved_at TIMESTAMPTZ
    )', app_schema, app_schema);
    EXECUTE format('CREATE INDEX IF NOT EXISTS idx_support_ticket_user_status ON %I.support_tickets(user_id, status)', app_schema);
END $$;
-- Group settings, coupon templates and provider balances use system_configs JSON.
