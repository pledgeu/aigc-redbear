-- Phase 17/18 verification. Every problem_count must be 0.
-- GUI clients such as DBeaver/Navicat/DataGrip should execute this file as plain SQL.
-- psql users can optionally enable ON_ERROR_STOP before running this file.

SELECT current_database() AS database_name, current_setting('server_version') AS server_version;

SELECT 'public_task_id_shape' AS check_name, count(*) AS problem_count
WHERE NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'hidata_ai'
      AND table_name = 'generate_tasks'
      AND column_name = 'task_id'
      AND data_type = 'character varying'
      AND character_maximum_length = 64
);

SELECT 'legacy_numeric_fk_columns_absent' AS check_name, count(*) AS problem_count
FROM (VALUES
    ('hidata_ai', 'generate_task_outputs'),
    ('hidata_ai', 'generation_outbox'),
    ('hidata_common', 'user_assets'),
    ('hidata_canvas', 'canvas_task_links')
) AS expected(table_schema, table_name)
WHERE EXISTS (
    SELECT 1 FROM information_schema.columns AS actual
    WHERE actual.table_schema = expected.table_schema
      AND actual.table_name = expected.table_name
      AND actual.column_name = 'task_id'
);

SELECT 'generation_task_pk_shapes' AS check_name, count(*) AS problem_count
FROM (VALUES
    ('hidata_ai', 'generate_task_outputs'),
    ('hidata_ai', 'generation_outbox'),
    ('hidata_common', 'user_assets'),
    ('hidata_canvas', 'canvas_task_links')
) AS expected(table_schema, table_name)
WHERE NOT EXISTS (
    SELECT 1 FROM information_schema.columns AS actual
    WHERE actual.table_schema = expected.table_schema
      AND actual.table_name = expected.table_name
      AND actual.column_name = 'generation_task_pk'
      AND actual.data_type = 'bigint'
);

SELECT 'legacy_generation_task_index_names_absent' AS check_name,
       count(*) AS problem_count
FROM (VALUES
    ('hidata_ai', 'idx_generate_task_outputs_task_id'),
    ('hidata_ai', 'idx_gen_outbox_task'),
    ('hidata_common', 'idx_user_assets_task_id'),
    ('hidata_canvas', 'idx_canvas_task_links_task')
) AS expected(table_schema, index_name)
WHERE to_regclass(format('%I.%I', expected.table_schema, expected.index_name))
      IS NOT NULL;

SELECT 'canonical_generation_task_indexes_present' AS check_name,
       count(*) AS problem_count
FROM (VALUES
    ('hidata_ai', 'idx_generate_task_outputs_generation_task_pk'),
    ('hidata_ai', 'idx_generation_outbox_generation_task_pk'),
    ('hidata_common', 'idx_user_assets_generation_task_pk'),
    ('hidata_canvas', 'idx_canvas_task_links_generation_task_pk')
) AS expected(table_schema, index_name)
WHERE to_regclass(format('%I.%I', expected.table_schema, expected.index_name))
      IS NULL;

SELECT 'canonical_generation_task_constraints_present' AS check_name,
       count(*) AS problem_count
FROM (VALUES
    ('hidata_ai', 'generation_outbox', 'fk_generation_outbox_generation_task_pk'),
    ('hidata_canvas', 'canvas_task_links',
        'fk_canvas_task_links_generation_task_pk')
) AS expected(table_schema, table_name, constraint_name)
WHERE NOT EXISTS (
    SELECT 1
    FROM pg_constraint AS constraint_record
    JOIN pg_class AS table_record ON table_record.oid = constraint_record.conrelid
    JOIN pg_namespace AS schema_record ON schema_record.oid = table_record.relnamespace
    WHERE schema_record.nspname = expected.table_schema
      AND table_record.relname = expected.table_name
      AND constraint_record.conname = expected.constraint_name
);

SELECT 'orphan_generate_task_outputs' AS check_name, count(*) AS problem_count
FROM hidata_ai.generate_task_outputs AS output
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = output.generation_task_pk
WHERE task.id IS NULL;

SELECT 'orphan_generation_outbox' AS check_name, count(*) AS problem_count
FROM hidata_ai.generation_outbox AS outbox
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = outbox.generation_task_pk
WHERE task.id IS NULL;

SELECT 'orphan_user_assets' AS check_name, count(*) AS problem_count
FROM hidata_common.user_assets AS asset
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = asset.generation_task_pk
WHERE asset.generation_task_pk IS NOT NULL AND task.id IS NULL;

SELECT 'orphan_canvas_task_links' AS check_name, count(*) AS problem_count
FROM hidata_canvas.canvas_task_links AS link
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = link.generation_task_pk
WHERE task.id IS NULL;
