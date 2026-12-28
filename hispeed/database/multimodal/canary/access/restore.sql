-- Only on an EMPTY isolated restore cluster, before a pg_restore with ACLs.
\set ON_ERROR_STOP on
BEGIN;
\ir _target.sql
DO $$
BEGIN
  IF current_database()<>'hsmm_canary'
    OR EXISTS (SELECT FROM pg_namespace WHERE nspname NOT LIKE 'pg\_%' AND nspname NOT IN ('public','information_schema'))
    OR EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace)
  THEN RAISE EXCEPTION 'Expected an empty isolated target'; END IF;
END $$;
\ir ../../roles/_groups.sql
\ir _create.sql
COMMIT;
