-- Stop registration only. Existing holds still need the deferred finalizer.
\set ON_ERROR_STOP on
BEGIN;
\ir ../canary/access/_guard.sql
SET LOCAL lock_timeout='2s';
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_trigger WHERE tgrelid='hidata_common.open_generations'::regclass
       AND tgname='native_journal_start' AND tgfoid='hs_mm.native_hold()'::regprocedure)
 THEN RAISE EXCEPTION 'Unexpected registration trigger'; END IF;
END $$;
ALTER TABLE hidata_common.open_generations DISABLE TRIGGER native_journal_start;
COMMIT;
