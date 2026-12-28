-- Global names. Never edit, reuse or take ownership of pre-existing principals.
CREATE ROLE hs_mm_observer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE hs_mm_pilot NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE hs_legacy_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT oid, rolname FROM pg_roles WHERE rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime')
    LOOP
        EXECUTE format('COMMENT ON ROLE %I IS %L', r.rolname,
                       format('hispeed/access/v1/%s/%s',current_database(),r.oid));
    END LOOP;
END $$;
