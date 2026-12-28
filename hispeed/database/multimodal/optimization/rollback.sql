-- Same database, target and run UUID as apply.sql. No implicit rollback of pre-existing indexes.
\set ON_ERROR_STOP on
\ir _guard.sql

DO $verify$
BEGIN
  IF EXISTS (SELECT FROM pg_temp.hsmm_check WHERE existing IS NOT NULL AND mark IS DISTINCT FROM expected) THEN
    RAISE EXCEPTION 'Missing or mismatched run marker. Refusing to drop this index';
  END IF;
END $verify$;
SELECT format('DROP INDEX CONCURRENTLY hidata_common.%I', idx)
FROM pg_temp.hsmm_check WHERE matches AND mark = expected
\gexec
DO $verify$
BEGIN
  IF EXISTS (SELECT FROM pg_temp.hsmm_check WHERE existing IS NOT NULL) THEN
    RAISE EXCEPTION 'Index still present';
  END IF;
END $verify$;
