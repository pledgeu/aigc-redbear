-- Fresh, empty database on an isolated cluster, before restoring an ACL-bearing post-install archive.
\set ON_ERROR_STOP on
BEGIN;
\ir _target.sql
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_namespace WHERE nspname NOT LIKE 'pg\_%'
               AND nspname NOT IN ('public','information_schema'))
       OR EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace) THEN
        RAISE EXCEPTION 'Requires a clean empty restore database';
    END IF;
END $$;
\ir _groups.sql
COMMIT;
