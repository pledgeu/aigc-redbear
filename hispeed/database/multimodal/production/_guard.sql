-- Owner session only. Validate database and marked identities before touching any object.
\ir ../canary/access/_guard.sql
\ir ../roles/_identity.sql
\ir ../canary/access/_identity.sql
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';
DO $$
BEGIN
 IF NOT pg_try_advisory_xact_lock(hashtext('hispeed.production.observe'),hashtext('v1'))
 THEN RAISE EXCEPTION 'Concurrent bridge migration'; END IF;
END $$;
