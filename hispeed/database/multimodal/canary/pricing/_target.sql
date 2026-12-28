SET LOCAL search_path = pg_catalog,hs_mm,hidata_common,pg_temp;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SELECT set_config('hs_mm.canary_db',:'target_db',true),
       set_config('hs_mm.canary_user',:'qa_user'::bigint::text,true),
       set_config('hs_mm.canary_app',:'qa_app'::uuid::text,true),
       set_config('hs_mm.canary_key',:'qa_key'::uuid::text,true) \g /dev/null
DO $$
BEGIN
    IF current_database()<>current_setting('hs_mm.canary_db')
       OR current_database() NOT IN ('hispeed','hsmm_canary')
       OR current_setting('server_version_num')::int<160000
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
       OR to_regprocedure('hs_mm.claim_task(bigint,bigint,integer)') IS NULL
       OR current_setting('hs_mm.canary_user')::bigint<=0
    THEN RAISE EXCEPTION 'Unexpected canary target'; END IF;
END $$;
