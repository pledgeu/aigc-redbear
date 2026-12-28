-- Do not drop memberships, owned objects, customer rows, or privileges in other databases.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
\ir _identity.sql
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
               WHERE r.rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime')) THEN
        RAISE EXCEPTION 'Drain consumers and revoke their memberships first';
    END IF;
END $$;
\set verb REVOKE
\set recipient FROM
\ir _acl.sql
DROP VIEW hs_mm_observe.users, hs_mm_observe.open_generations, hs_mm_observe.generate_tasks,
          hs_mm_access.system_configs, hs_mm_access.open_api_keys, hs_mm_access.ai_providers,
          hs_mm_access.open_webhook_configs;
DROP SCHEMA hs_mm_observe, hs_mm_access RESTRICT;
DROP ROLE hs_mm_observer, hs_mm_pilot, hs_legacy_runtime;
COMMIT;
