-- Revert service attachment only. Keep NOLOGIN groups and their views for independent restore/rollback.
-- Drain and disable logins first. Never revoke privileges on unrecognized roles or remove owned objects.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
\ir ../../roles/_identity.sql
\ir _identity.sql
DO $$
BEGIN
  IF EXISTS (
    SELECT FROM pg_roles r WHERE r.rolname IN
      ('hs_login_api','hs_login_admin','hs_login_worker','hs_login_webhook','hs_login_maintenance','hs_login_pilot','hs_login_observer')
    AND (r.rolcanlogin OR EXISTS(SELECT FROM pg_stat_activity a WHERE a.usesysid=r.oid))
  ) THEN RAISE EXCEPTION 'Drain and disable all service logins first'; END IF;
END $$;
\set verb REVOKE
\set recipient FROM
\ir _acl.sql
DROP ROLE hs_login_pilot,hs_login_observer,hs_login_api,hs_login_worker,hs_login_maintenance,hs_login_webhook,hs_login_admin;
COMMIT;
