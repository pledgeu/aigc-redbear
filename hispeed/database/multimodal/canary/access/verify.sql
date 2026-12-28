\set ON_ERROR_STOP on
BEGIN READ ONLY;
\ir _guard.sql
\ir ../../roles/_audit.sql
\ir _audit.sql
COMMIT;
