-- Phase 16: rename only the public Common generation identifier.
-- This script never changes generate_tasks.id or any numeric FK column/value.
-- Run manually only after verifying the task table and backing up its schema and data.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '5min';
SELECT pg_advisory_xact_lock(hashtext('hidata.phase16.common-task-id'));

DO $$
BEGIN
    IF current_database() <> 'hidata_aigc' THEN
        RAISE EXCEPTION 'Wrong database: expected hidata_aigc, got %', current_database();
    END IF;
    IF to_regclass('hidata_ai.generate_tasks') IS NULL THEN
        RAISE EXCEPTION 'Required table hidata_ai.generate_tasks does not exist';
    END IF;
END $$;

LOCK TABLE hidata_ai.generate_tasks IN ACCESS EXCLUSIVE MODE;

DO $$
DECLARE
    source_exists boolean;
    target_exists boolean;
BEGIN
    SELECT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'hidata_ai' AND table_name = 'generate_tasks'
          AND column_name = 'task_no'
    ) INTO source_exists;
    SELECT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'hidata_ai' AND table_name = 'generate_tasks'
          AND column_name = 'task_id'
    ) INTO target_exists;

    IF source_exists AND target_exists THEN
        RAISE EXCEPTION 'Both task_no and task_id exist; inspect before migration';
    END IF;
    IF NOT source_exists AND NOT target_exists THEN
        RAISE EXCEPTION 'Neither task_no nor task_id exists';
    END IF;
    IF source_exists THEN
        ALTER TABLE hidata_ai.generate_tasks RENAME COLUMN task_no TO task_id;
    END IF;
END $$;

DO $$
DECLARE
    public_id_attnum smallint;
    unique_constraint_name text;
    problem_count bigint;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'hidata_ai'
          AND table_name = 'generate_tasks'
          AND column_name = 'id'
          AND data_type = 'bigint'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'generate_tasks.id is not the expected bigint NOT NULL primary key column';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'hidata_ai.generate_tasks'::regclass
          AND contype = 'p'
          AND conkey = ARRAY[(
              SELECT attnum FROM pg_attribute
              WHERE attrelid = 'hidata_ai.generate_tasks'::regclass
                AND attname = 'id' AND NOT attisdropped
          )]::smallint[]
    ) THEN
        RAISE EXCEPTION 'generate_tasks.id primary key constraint is missing or changed';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'hidata_ai'
          AND table_name = 'generate_tasks'
          AND column_name = 'task_id'
          AND data_type = 'character varying'
          AND character_maximum_length = 64
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'generate_tasks.task_id must be varchar(64) NOT NULL';
    END IF;

    SELECT count(*) INTO problem_count
    FROM hidata_ai.generate_tasks
    WHERE btrim(task_id) = '';
    IF problem_count > 0 THEN
        RAISE EXCEPTION 'generate_tasks.task_id contains % blank values', problem_count;
    END IF;

    SELECT count(*) INTO problem_count
    FROM (
        SELECT task_id
        FROM hidata_ai.generate_tasks
        GROUP BY task_id
        HAVING count(*) > 1
    ) AS duplicates;
    IF problem_count > 0 THEN
        RAISE EXCEPTION 'generate_tasks.task_id contains % duplicate values', problem_count;
    END IF;

    SELECT attnum INTO public_id_attnum
    FROM pg_attribute
    WHERE attrelid = 'hidata_ai.generate_tasks'::regclass
      AND attname = 'task_id'
      AND NOT attisdropped;

    SELECT conname INTO unique_constraint_name
    FROM pg_constraint
    WHERE conrelid = 'hidata_ai.generate_tasks'::regclass
      AND contype = 'u'
      AND conkey = ARRAY[public_id_attnum]::smallint[]
    LIMIT 1;

    IF unique_constraint_name IS NULL THEN
        RAISE EXCEPTION 'Unique constraint for generate_tasks.task_id was not found';
    END IF;
    IF unique_constraint_name <> 'uk_generate_tasks_task_id' THEN
        IF EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'hidata_ai.generate_tasks'::regclass
              AND conname = 'uk_generate_tasks_task_id'
        ) THEN
            RAISE EXCEPTION 'Constraint name uk_generate_tasks_task_id is already used by another constraint';
        END IF;
        EXECUTE format(
            'ALTER TABLE hidata_ai.generate_tasks RENAME CONSTRAINT %I TO uk_generate_tasks_task_id',
            unique_constraint_name
        );
    END IF;
END $$;

COMMENT ON COLUMN hidata_ai.generate_tasks.task_id IS
    'Public opaque task identifier used by APIs, polling, logs, and cross-service references';

COMMIT;
