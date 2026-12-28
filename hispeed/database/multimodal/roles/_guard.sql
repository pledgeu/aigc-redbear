\ir _target.sql
DO $$
BEGIN
    IF obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR to_regclass('hs_mm.task_control') IS NULL
       OR to_regprocedure('hs_mm.capture_request(uuid)') IS NULL
       OR to_regprocedure('hs_mm.claim_task(bigint,bigint,integer)') IS NULL THEN
        RAISE EXCEPTION 'Requires standalone v1 with P0, P1 and P2';
    END IF;
END $$;
