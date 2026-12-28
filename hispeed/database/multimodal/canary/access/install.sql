-- Run using psql -X -v ON_ERROR_STOP=1 -v target_db=hispeed -f install.sql as the database owner.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
SELECT count(*)=0 AS no_groups FROM pg_roles WHERE rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime') \gset
\if :no_groups
  \ir ../../roles/_groups.sql
  \ir ../../roles/_views.sql
  \set verb GRANT
  \set recipient TO
  \ir ../../roles/_acl.sql
\endif
\ir ../../roles/_audit.sql
SELECT count(*)=0 AS first_install FROM pg_roles WHERE rolname IN
 ('hs_login_api','hs_login_admin','hs_login_worker','hs_login_webhook','hs_login_maintenance','hs_login_pilot','hs_login_observer') \gset
\if :first_install
  \ir _create.sql
\endif
\ir _identity.sql
\set verb GRANT
\set recipient TO
\ir _acl.sql
\ir _audit.sql
COMMIT;
