-- Phase 16 verification. Every problem_count must be 0.
-- Numeric PK/FK columns are deliberately checked because phase 16 must not change them.

SELECT current_database() AS database_name, current_setting('server_version') AS server_version;

SELECT 'legacy_public_column_absent' AS check_name, count(*) AS problem_count
FROM information_schema.columns
WHERE table_schema = 'hidata_ai' AND table_name = 'generate_tasks'
  AND column_name = 'task_no';

SELECT 'public_task_id_shape' AS check_name, count(*) AS problem_count
WHERE NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'hidata_ai' AND table_name = 'generate_tasks'
      AND column_name = 'task_id' AND data_type = 'character varying'
      AND character_maximum_length = 64 AND is_nullable = 'NO'
);

SELECT 'public_task_id_blank' AS check_name, count(*) AS problem_count
FROM hidata_ai.generate_tasks
WHERE btrim(task_id) = '';

SELECT 'public_task_id_duplicate' AS check_name, count(*) AS problem_count
FROM (
    SELECT task_id FROM hidata_ai.generate_tasks
    GROUP BY task_id HAVING count(*) > 1
) AS duplicates;

SELECT 'public_task_id_unique_constraint' AS check_name, count(*) AS problem_count
WHERE NOT EXISTS (
    SELECT 1
    FROM pg_constraint AS constraint_info
    JOIN pg_attribute AS column_info
      ON column_info.attrelid = constraint_info.conrelid
     AND column_info.attnum = ANY (constraint_info.conkey)
    WHERE constraint_info.conrelid = 'hidata_ai.generate_tasks'::regclass
      AND constraint_info.conname = 'uk_generate_tasks_task_id'
      AND constraint_info.contype = 'u'
      AND cardinality(constraint_info.conkey) = 1
      AND column_info.attname = 'task_id'
);

SELECT 'internal_primary_key_shape' AS check_name, count(*) AS problem_count
WHERE NOT EXISTS (
    SELECT 1
    FROM information_schema.columns AS column_info
    JOIN pg_attribute AS attribute_info
      ON attribute_info.attrelid = 'hidata_ai.generate_tasks'::regclass
     AND attribute_info.attname = column_info.column_name
    JOIN pg_constraint AS constraint_info
      ON constraint_info.conrelid = attribute_info.attrelid
     AND constraint_info.contype = 'p'
     AND constraint_info.conkey = ARRAY[attribute_info.attnum]::smallint[]
    WHERE column_info.table_schema = 'hidata_ai'
      AND column_info.table_name = 'generate_tasks'
      AND column_info.column_name = 'id'
      AND column_info.data_type = 'bigint'
      AND column_info.is_nullable = 'NO'
);

SELECT 'numeric_fk_column_shapes' AS check_name, count(*) AS problem_count
FROM (VALUES
    ('hidata_ai', 'generate_task_outputs', 'task_id'),
    ('hidata_ai', 'generation_outbox', 'task_id'),
    ('hidata_common', 'user_assets', 'task_id')
) AS expected(table_schema, table_name, column_name)
WHERE NOT EXISTS (
    SELECT 1 FROM information_schema.columns AS actual
    WHERE actual.table_schema = expected.table_schema
      AND actual.table_name = expected.table_name
      AND actual.column_name = expected.column_name
      AND actual.data_type = 'bigint'
);

SELECT 'orphan_generate_task_outputs' AS check_name, count(*) AS problem_count
FROM hidata_ai.generate_task_outputs AS output
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = output.task_id
WHERE task.id IS NULL;

SELECT 'orphan_generation_outbox' AS check_name, count(*) AS problem_count
FROM hidata_ai.generation_outbox AS outbox
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = outbox.task_id
WHERE task.id IS NULL;

SELECT 'orphan_user_assets' AS check_name, count(*) AS problem_count
FROM hidata_common.user_assets AS asset
LEFT JOIN hidata_ai.generate_tasks AS task ON task.id = asset.task_id
WHERE asset.task_id IS NOT NULL AND task.id IS NULL;
