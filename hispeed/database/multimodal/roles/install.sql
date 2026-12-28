-- Explicit opt-in. No new login, role membership, credential, ownership or change to legacy logins.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
\ir _groups.sql
\ir _views.sql
\set verb GRANT
\set recipient TO
\ir _acl.sql
\ir _audit.sql
COMMIT;
