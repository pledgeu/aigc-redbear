-- psql -X -v pilot_gt=... -f reconcile.sql. Only the three disabled QA-account samples.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,hs_mm_observe,hs_mm_access,hs_mm,hidata_common,pg_temp;
SET LOCAL statement_timeout='10s';
SET LOCAL lock_timeout='2s';
\ir _evidence.sql
COMMIT;
