-- Prepare profiles and sealed prices for subsequent publication versions.
\set ON_ERROR_STOP on
BEGIN;
\ir ../canary/access/_guard.sql
SET LOCAL lock_timeout='2s';
\ir catalog.sql
COMMIT;
