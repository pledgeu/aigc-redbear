-- Phase 16 rollback. Stop every process configured for task_id before running.
-- This restores only the public identifier's physical column/constraint names.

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
    public_id_attnum smallint;
    unique_constraint_name text;
    problem_count bigint;
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'hidata_ai' AND table_name = 'generate_tasks'
          AND column_name = 'task_no'
    ) THEN
        RAISE EXCEPTION 'Rollback blocked: task_no already exists';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'hidata_ai' AND table_name = 'generate_tasks'
          AND column_name = 'task_id' AND data_type = 'character varying'
          AND character_maximum_length = 64 AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'Rollback blocked: task_id is missing or has an unexpected shape';
    END IF;

    SELECT count(*) INTO problem_count
    FROM hidata_ai.generate_tasks
    WHERE btrim(task_id) = '';
    IF problem_count > 0 THEN
        RAISE EXCEPTION 'Rollback blocked: task_id contains % blank values', problem_count;
    END IF;

    SELECT attnum INTO public_id_attnum
    FROM pg_attribute
    WHERE attrelid = 'hidata_ai.generate_tasks'::regclass
      AND attname = 'task_id' AND NOT attisdropped;
    SELECT conname INTO unique_constraint_name
    FROM pg_constraint
    WHERE conrelid = 'hidata_ai.generate_tasks'::regclass
      AND contype = 'u'
      AND conkey = ARRAY[public_id_attnum]::smallint[]
    LIMIT 1;
    IF unique_constraint_name IS NULL THEN
        RAISE EXCEPTION 'Rollback blocked: unique constraint for task_id was not found';
    END IF;

    ALTER TABLE hidata_ai.generate_tasks RENAME COLUMN task_id TO task_no;

    IF unique_constraint_name <> 'uk_generate_tasks_task_no' THEN
        IF EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'hidata_ai.generate_tasks'::regclass
              AND conname = 'uk_generate_tasks_task_no'
        ) THEN
            RAISE EXCEPTION 'Constraint name uk_generate_tasks_task_no is already used';
        END IF;
        EXECUTE format(
            'ALTER TABLE hidata_ai.generate_tasks RENAME CONSTRAINT %I TO uk_generate_tasks_task_no',
            unique_constraint_name
        );
    END IF;
END $$;

COMMENT ON COLUMN hidata_ai.generate_tasks.task_no IS
    'Legacy physical column for the public task identifier; application contract remains task_id';

COMMIT;
