-- Only included by apply.sql and rollback.sql. Use a new psql -X session for each operation.
\set ON_ERROR_STOP on
SET search_path = pg_catalog, pg_temp;
SET lock_timeout = '5s';
SET statement_timeout = '30min';

-- All three variables are required, are quoted as literals and cannot supply DDL.
CREATE TEMP TABLE hsmm_choice AS
SELECT :'hsmm_database'::text AS db, :'hsmm_run'::uuid AS run, c.*
FROM (VALUES
  ('history', 'open_generations', 'ix_hsmm_generation_model_history',
   '(application_id, public_model, created_at DESC, id DESC)'),
  ('webhook', 'open_webhook_deliveries', 'ix_hsmm_hook_awaiting',
   '(created_at) INCLUDE (id, generation_id) WHERE ((status)::text = ''awaiting''::text)')
) AS c(target, tbl, idx, spec)
WHERE c.target = :'hsmm_target';

DO $guard$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_temp.hsmm_choice WHERE db = current_database())
     OR current_database() IN ('postgres', 'template0', 'template1')
     OR pg_is_in_recovery()
     OR current_setting('server_version_num')::integer < 160000 THEN
    RAISE EXCEPTION 'Expected named writable PostgreSQL 16+ database and history or webhook';
  END IF;
  IF NOT pg_try_advisory_lock(hashtext('hispeed.multimodal'), hashtext('optional_indexes_v1')) THEN
    RAISE EXCEPTION 'Another optional index operation is running';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_class WHERE oid = to_regclass('public.hispeed_schema_version')
                 AND relkind = 'r' AND relpersistence = 'p') THEN
    RAISE EXCEPTION 'Standalone HiSpeed database marker required';
  END IF;
  IF (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
     OR EXISTS (SELECT FROM (VALUES ('open_generations'), ('generate_tasks'), ('open_webhook_deliveries')) AS t(name)
                WHERE NOT EXISTS (SELECT FROM pg_class
                  WHERE oid = to_regclass('hidata_common.' || t.name) AND relkind = 'r' AND relpersistence = 'p'))
     OR EXISTS (
       SELECT FROM (VALUES
         ('open_generations','id','uuid'), ('open_generations','application_id','uuid'),
         ('open_generations','public_model','varchar'), ('open_generations','created_at','timestamptz'),
         ('open_generations','task_id','int8'), ('generate_tasks','id','int8'),
         ('generate_tasks','task_id','varchar'), ('generate_tasks','status','varchar'),
         ('generate_tasks','result_summary','jsonb'), ('open_webhook_deliveries','id','uuid'),
         ('open_webhook_deliveries','generation_id','uuid'), ('open_webhook_deliveries','status','varchar'),
         ('open_webhook_deliveries','created_at','timestamptz')
       ) AS req(tbl, col, typ)
       WHERE NOT EXISTS (SELECT FROM pg_attribute
         WHERE attrelid = to_regclass('hidata_common.' || req.tbl) AND attname = req.col
           AND atttypid = req.typ::regtype AND NOT attisdropped)
     ) THEN
    RAISE EXCEPTION 'Expected standalone v1 task, application and webhook layout';
  END IF;
END $guard$;

-- Re-evaluate OID, readiness, definition and marker each time this view is read.
CREATE TEMP VIEW hsmm_check AS
SELECT c.*, x.oid AS existing,
       i.indisready AND i.indisvalid AND i.indislive AND NOT i.indisreplident
       AND NOT i.indisclustered AND i.indrelid = to_regclass('hidata_common.' || c.tbl)
       AND pg_get_indexdef(i.indexrelid) =
           format('CREATE INDEX %I ON hidata_common.%I USING btree %s', c.idx, c.tbl, c.spec) AS matches,
       obj_description(x.oid, 'pg_class') AS mark,
       format('hsmm-opt-v1 db=%s run=%s idx=%s oid=%s', c.db, c.run, c.idx, x.oid) AS expected
FROM pg_temp.hsmm_choice c
LEFT JOIN pg_class x ON x.oid = to_regclass('hidata_common.' || c.idx)
LEFT JOIN pg_index i ON i.indexrelid = x.oid;

DO $check$
BEGIN
  IF EXISTS (SELECT FROM pg_temp.hsmm_check WHERE existing IS NOT NULL AND matches IS NOT TRUE) THEN
    RAISE EXCEPTION 'Name collision, invalid, changed or repurposed index. Inspect before continuing';
  END IF;
END $check$;
SELECT db, run, target, idx, existing, mark FROM pg_temp.hsmm_check;
