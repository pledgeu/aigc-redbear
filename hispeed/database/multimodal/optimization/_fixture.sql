-- Only benchmark.py creates the disposable cluster, schema and database accepted here.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL TIME ZONE 'UTC';
DO $lab$
BEGIN
  IF current_database() !~ '^hsmm_lab_opt_[0-9a-f]{12}$'
     OR current_user <> 'hsmm_lab_owner'
     OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses') <> ''
     OR current_setting('data_directory') !~ '^(/private)?/tmp/hsmm-opt-[a-z0-9_-]+/data$'
     OR obj_description('public.hispeed_schema_version'::regclass, 'pg_class')
        IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.'
     OR EXISTS (SELECT FROM hidata_common.users)
     OR EXISTS (SELECT FROM hidata_common.generate_tasks)
     OR EXISTS (SELECT FROM hidata_common.open_generations)
     OR EXISTS (SELECT FROM hidata_common.open_webhook_deliveries) THEN
    RAISE EXCEPTION 'Only the isolated empty benchmark.py fixture is accepted';
  END IF;
END $lab$;
SET LOCAL search_path = hidata_common, pg_temp;

INSERT INTO users (id, account, password_hash, role, status, created_at, updated_at)
VALUES (1, 'synthetic', '!', 'user', 1, now(), now());
INSERT INTO open_applications (id, owner_id, name, created_at)
VALUES (md5('app')::uuid, 1, 'synthetic', now());
INSERT INTO open_webhook_configs (id, application_id, version, url, enabled, encrypted_key, updated_at)
VALUES (1, md5('app')::uuid, 1, 'https://example.invalid', true, 'dummy', now());
INSERT INTO ai_models
  (id, code, name, model_type, input_types, output_types, default_params, pricing_config, status, created_at, updated_at)
SELECT i, 'image-' || i, 'synthetic', 'image', '["text"]', '["image"]', '{}', '{}', 1, now(), now()
FROM generate_series(1,200) i;

-- A backlog of 10,000 queued tasks, plus 10,000 completed tasks awaiting callback materialization.
INSERT INTO generate_tasks
  (id, task_id, user_id, model_id, task_type, status, progress, params, input_files, result_summary,
   pricing_snapshot, quoted_point, cost_point, dispatch_status, dispatch_attempts, last_dispatch_at,
   submitted_at, finished_at, created_at, updated_at)
SELECT n, 'GT-' || n, 1, 1 + n % 200, 'text_to_image', CASE WHEN n > 90000 THEN 'pending' ELSE 'success' END,
       CASE WHEN n > 90000 THEN 0 ELSE 100 END, '{}', '[]',
       '{}', '{}', 1, CASE WHEN n > 90000 THEN 0 ELSE 1 END,
       CASE WHEN n > 90000 AND n % 2 = 1 THEN 'pending' ELSE 'published' END,
       CASE WHEN n > 90000 AND n % 2 = 1 THEN 0 ELSE 1 END,
       CASE WHEN n <= 90000 OR n % 2 = 0 THEN ts + interval '0.5 second' END,
       ts, CASE WHEN n <= 90000 THEN ts + interval '1 second' END, ts, ts
FROM (SELECT n, timestamptz '2026-01-01' + n * interval '1 second' AS ts FROM generate_series(1,100000) n) data;

INSERT INTO open_generations (id, application_id, task_id, public_model, source, idempotency_digest,
                              request_hash, snapshot, created_at)
SELECT md5(task_id)::uuid, md5('app')::uuid, id, 'image-' || model_id, 'playground', md5(task_id),
       md5(task_id), '{}', created_at FROM generate_tasks;
INSERT INTO open_webhook_deliveries (id, generation_id, config_id, status, event_type, payload, attempts,
                                      cycle_attempts, manual_retries, last_error, created_at, delivered_at)
SELECT md5('event' || id)::uuid, id, 1, CASE WHEN task_id > 80000 THEN 'awaiting' ELSE 'delivered' END,
       '', '', 0, 0, 0, '', created_at, CASE WHEN task_id <= 80000 THEN created_at + interval '2 seconds' END
FROM open_generations;
COMMIT;
VACUUM (ANALYZE) hidata_common.ai_models, hidata_common.open_generations,
                 hidata_common.generate_tasks, hidata_common.open_webhook_deliveries;
