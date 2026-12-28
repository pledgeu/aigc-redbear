-- Disable new admissions and sends. Do not release unresolved provider jobs.
\set ON_ERROR_STOP on
BEGIN;
\ir _target.sql
\ir _identity.sql
\ir _close.sql
COMMIT;
