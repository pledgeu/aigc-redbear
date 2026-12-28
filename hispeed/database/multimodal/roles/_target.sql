-- Include within a transaction from a fresh psql -X session.
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';
SELECT set_config('hs_mm.role_target', :'target_db', true) AS checked_database \gset
DO $$
BEGIN
    IF current_database() <> current_setting('hs_mm.role_target')
       OR current_setting('server_version_num')::int < 160000
       OR current_database() IN ('postgres','template0','template1') THEN
        RAISE EXCEPTION 'Check target_db and PostgreSQL version';
    END IF;
END $$;
