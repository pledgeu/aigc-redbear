-- Synthetic rows. Run only in verify.py's fresh socket-only cluster.
BEGIN;
SET LOCAL search_path=pg_catalog,hidata_common,pg_temp;
DO $$
DECLARE
    s record;
    cn uuid;
    app uuid := gen_random_uuid();
    api_key uuid := gen_random_uuid();
    vendor bigint;
    model text;
    snapshot jsonb;
BEGIN
    IF current_database()<>'hsmm_lab_receipts' OR current_setting('listen_addresses')<>''
       OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
           IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.'
    THEN RAISE EXCEPTION 'Laboratory fixture only'; END IF;
    INSERT INTO users(id,account,password_hash,role,status,created_at,updated_at)
    VALUES(1,'hsverify_mm_fixture','!','user',2,now(),now());
    INSERT INTO open_applications VALUES(app,1,'lab',now());
    INSERT INTO open_api_keys VALUES(api_key,app,'demo','synthetic',repeat('0',64),false,now(),NULL,NULL);
    INSERT INTO ai_providers VALUES(1,'open_media_v1','lab','mixed','{}',1,now(),now()),
                                   (2,'dreamkey','lab','video','{}',1,now(),now());
    FOR s IN SELECT * FROM (VALUES
        (1,'image','doubao-seedream-5-5','doubao-seedream-5-5',6,'1.5','open_media_v1','settled',
         '0.117432','0.28770840000000003',44,18),
        (2,'audio','doubao-tts-2.0','doubao-tts-2.0',6,'1.5','open_media_v1','settled',
         '0.010174','0.0115488',2,2),
        (3,'video','dreamkey-seedance-2-5','doubao-seedance-2-5-260628',1,'1.6','osprey','estimated',
         '1.7654','1.923558',308,283)
    ) AS x(id,family,model_id,public_id,version,multiplier,provider,source,cny,reserve,quoted,charged)
    LOOP
        cn:=NULL;
        vendor:=2;
        model:=s.model_id;
        IF s.family<>'video' THEN
            cn:=gen_random_uuid();
            vendor:=1;
            model:='openmedia-'||s.family;
            INSERT INTO open_media_connections VALUES(cn,'lab','token6688_runtime_v1','text_to_'||s.family,
                'https://example.invalid','test.'||s.family,'','','','{}','{}','','!',true,now());
        END IF;
        INSERT INTO ai_models VALUES(s.id,vendor,model,s.family,s.family,'["text"]',jsonb_build_array(s.family),
           '{}','{}',1,now(),now());
        INSERT INTO open_model_publications VALUES(s.id,s.model_id,s.id,'text_to_'||s.family,NULL,cn,
            s.family,'','{}','{}','{}',s.version,true,'{}',now(),now());
        INSERT INTO open_model_publication_versions VALUES(s.id,s.id,s.id,NULL,cn,s.version,
            jsonb_build_object('model_code',model,'parameters','{}'::jsonb,'defaults','{}'::jsonb,
                               'retail_multiplier',s.multiplier),now());
        snapshot:=jsonb_build_object(
            'commercial',jsonb_build_object('sale',jsonb_build_object('multiplier',s.multiplier),
                                            'require_cost_receipt',true),
            'quote_result',jsonb_build_object('provider_cost_cny',s.reserve),
            'policy',jsonb_build_object('point_value_cny','0.01'),
            'settlement_result',jsonb_build_object('provider_cost_cny',s.cny,'cost_currency','CNY',
                'cost_source','supplier_receipt','usage',jsonb_build_object('provider_name',s.provider,
                   'usage',jsonb_build_object('provider_cost_cny',s.cny))));
        INSERT INTO generate_tasks(id,task_id,user_id,model_id,task_type,status,progress,params,input_files,
            result_summary,pricing_snapshot,quoted_point,cost_point,provider_task_id,dispatch_status,
            dispatch_attempts,submitted_at,created_at,updated_at)
        VALUES(s.id,'GT-'||s.family,1,s.id,'text_to_'||s.family,'success',100,'{}','[]',
            jsonb_build_object('provider_metadata',jsonb_build_object('seedance_channel',s.provider)),
            snapshot,s.quoted,s.charged,'job-'||s.id,'published',1,now(),now()+interval '1 hour',now());
        INSERT INTO open_generations VALUES(gen_random_uuid(),app,api_key,s.id,s.public_id,'api',
            repeat(s.id::text,64),repeat('d',64),jsonb_build_object('release',jsonb_build_object(
              'public_id',s.public_id,'version',s.version,'model_code',model,
              'provider_code',CASE WHEN vendor=1 THEN 'open_media_v1' ELSE 'dreamkey' END,
              'connection',coalesce(cn::text,''))),now());
        INSERT INTO provider_balance_calls VALUES('GT-'||s.family,s.provider,
            CASE WHEN vendor=1 THEN model ELSE s.public_id END,s.family,'job-'||s.id,'success',true,
            s.cny::numeric,s.source,false,0,now(),now());
    END LOOP;
END $$;
COMMIT;
