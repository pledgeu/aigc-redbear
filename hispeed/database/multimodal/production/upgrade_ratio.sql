-- Only replace the verified read projection. No changes to orders or funds.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
\ir _audit.sql
\ir _seedance.sql
\ir _audit.sql
COMMIT;
