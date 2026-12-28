-- Phase 17 preparation: normalize bigint relations to generate_tasks.id.
-- Execute manually only during the coordinated phase 18 cutover.
-- GUI clients such as DBeaver/Navicat/DataGrip should execute this file as plain SQL.
-- psql users can optionally enable ON_ERROR_STOP before running this file.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $$
DECLARE
    target record;
    old_exists boolean;
    new_exists boolean;
    actual_type text;
BEGIN
    IF current_database() <> 'hidata_aigc' THEN
        RAISE EXCEPTION 'Wrong database: expected hidata_aigc, got %', current_database();
    END IF;

    PERFORM pg_advisory_xact_lock(hashtext('hidata_aigc.phase_17_generation_task_fk'));

    FOR target IN
        SELECT *
        FROM (VALUES
            ('hidata_ai', 'generate_task_outputs'),
            ('hidata_ai', 'generation_outbox'),
            ('hidata_common', 'user_assets'),
            ('hidata_canvas', 'canvas_task_links')
        ) AS expected(table_schema, table_name)
    LOOP
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = target.table_schema
              AND table_name = target.table_name
              AND column_name = 'task_id'
        ) INTO old_exists;

        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = target.table_schema
              AND table_name = target.table_name
              AND column_name = 'generation_task_pk'
        ) INTO new_exists;

        IF old_exists AND new_exists THEN
            RAISE EXCEPTION 'Both task_id and generation_task_pk exist on %.%',
                target.table_schema, target.table_name;
        ELSIF NOT old_exists AND NOT new_exists THEN
            RAISE EXCEPTION 'Neither task_id nor generation_task_pk exists on %.%',
                target.table_schema, target.table_name;
        END IF;

        SELECT data_type
        INTO actual_type
        FROM information_schema.columns
        WHERE table_schema = target.table_schema
          AND table_name = target.table_name
          AND column_name = CASE WHEN old_exists THEN 'task_id' ELSE 'generation_task_pk' END;

        IF actual_type <> 'bigint' THEN
            RAISE EXCEPTION 'Expected bigint on %.%, got %',
                target.table_schema, target.table_name, actual_type;
        END IF;

        IF old_exists THEN
            EXECUTE format(
                'ALTER TABLE %I.%I RENAME COLUMN task_id TO generation_task_pk',
                target.table_schema,
                target.table_name
            );
        END IF;
    END LOOP;
END $$;

DO $$
DECLARE
    target record;
    old_exists boolean;
    new_exists boolean;
BEGIN
    FOR target IN
        SELECT *
        FROM (VALUES
            ('hidata_ai', 'idx_generate_task_outputs_task_id',
                'idx_generate_task_outputs_generation_task_pk'),
            ('hidata_ai', 'idx_gen_outbox_task',
                'idx_generation_outbox_generation_task_pk'),
            ('hidata_common', 'idx_user_assets_task_id',
                'idx_user_assets_generation_task_pk'),
            ('hidata_canvas', 'idx_canvas_task_links_task',
                'idx_canvas_task_links_generation_task_pk')
        ) AS expected(table_schema, old_name, new_name)
    LOOP
        old_exists := to_regclass(format('%I.%I', target.table_schema, target.old_name))
            IS NOT NULL;
        new_exists := to_regclass(format('%I.%I', target.table_schema, target.new_name))
            IS NOT NULL;

        IF old_exists AND new_exists THEN
            RAISE EXCEPTION 'Both index names exist: %.% and %.%',
                target.table_schema, target.old_name,
                target.table_schema, target.new_name;
        ELSIF NOT old_exists AND NOT new_exists THEN
            RAISE EXCEPTION 'Neither index name exists: %.% or %.%',
                target.table_schema, target.old_name,
                target.table_schema, target.new_name;
        ELSIF old_exists THEN
            EXECUTE format(
                'ALTER INDEX %I.%I RENAME TO %I',
                target.table_schema,
                target.old_name,
                target.new_name
            );
        END IF;
    END LOOP;

    FOR target IN
        SELECT *
        FROM (VALUES
            ('hidata_ai', 'generation_outbox', 'generation_outbox_task_id_fkey',
                'fk_generation_outbox_generation_task_pk'),
            ('hidata_canvas', 'canvas_task_links', 'fk_canvas_task_links_task',
                'fk_canvas_task_links_generation_task_pk')
        ) AS expected(table_schema, table_name, old_name, new_name)
    LOOP
        SELECT EXISTS (
            SELECT 1
            FROM pg_constraint AS constraint_record
            JOIN pg_class AS table_record
              ON table_record.oid = constraint_record.conrelid
            JOIN pg_namespace AS schema_record
              ON schema_record.oid = table_record.relnamespace
            WHERE schema_record.nspname = target.table_schema
              AND table_record.relname = target.table_name
              AND constraint_record.conname = target.old_name
        ) INTO old_exists;

        SELECT EXISTS (
            SELECT 1
            FROM pg_constraint AS constraint_record
            JOIN pg_class AS table_record
              ON table_record.oid = constraint_record.conrelid
            JOIN pg_namespace AS schema_record
              ON schema_record.oid = table_record.relnamespace
            WHERE schema_record.nspname = target.table_schema
              AND table_record.relname = target.table_name
              AND constraint_record.conname = target.new_name
        ) INTO new_exists;

        IF old_exists AND new_exists THEN
            RAISE EXCEPTION 'Both constraint names exist on %.%: % and %',
                target.table_schema, target.table_name,
                target.old_name, target.new_name;
        ELSIF NOT old_exists AND NOT new_exists THEN
            RAISE EXCEPTION 'Neither constraint name exists on %.%: % or %',
                target.table_schema, target.table_name,
                target.old_name, target.new_name;
        ELSIF old_exists THEN
            EXECUTE format(
                'ALTER TABLE %I.%I RENAME CONSTRAINT %I TO %I',
                target.table_schema,
                target.table_name,
                target.old_name,
                target.new_name
            );
        END IF;
    END LOOP;
END $$;

COMMIT;
