-- 仅供本目录独立回归。使用完整 P0/P1 目录和请求表，下面只插入合成测试数据。
BEGIN;
SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
DO $$ BEGIN
    IF current_database() !~ '^hsmm_lab_[a-z0-9_]+$'
       OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
            IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.'
    THEN RAISE EXCEPTION 'isolated wallet fixture required'; END IF;
END $$;
INSERT INTO ai_providers VALUES (1,'demo','demo','image','{}',1,now(),now());
INSERT INTO ai_models VALUES (1,1,'demo','demo','image','["text"]','["image"]','{}','{}',1,now(),now());
INSERT INTO open_model_publications VALUES
    (1,'demo-image',1,'text_to_image',NULL,NULL,'demo','','{}','{}','{}',1,true,'{}',now(),now());
INSERT INTO open_model_publication_versions VALUES(1,1,1,NULL,NULL,1,'{}',now());
INSERT INTO capabilities(id,publication_id,version,family,operation,execution)
    VALUES (1,1,1,'image','generate','async');
INSERT INTO ports VALUES (1,'in','prompt','text',1,1),(1,'out','result','image',1,1);
UPDATE capabilities SET enabled=true WHERE id=1;
INSERT INTO tariffs(id,capability_id,side,currency,starts_at) VALUES (1,1,'sale','CNY',now()-interval '1 hour');
INSERT INTO rates VALUES (1,'image.out','base',1,.10,true);
UPDATE tariffs SET sealed=true WHERE id=1;
INSERT INTO provider_accounts VALUES (1,1,'synthetic',true);
INSERT INTO provider_models VALUES (1,1,'demo','1');
INSERT INTO channels(id,provider_id,account_id,code,revision,endpoint,protocol,secret_ref,state)
    VALUES (1,1,1,'demo',1,'https://provider.invalid','native','vault/demo/v1','enabled');
INSERT INTO channel_health(channel_id,state) VALUES (1,'healthy');
INSERT INTO routes(id,capability_id,provider_id,channel_id,provider_model_id,enabled)
    VALUES (1,1,1,1,1,true);
INSERT INTO tariffs(id,capability_id,side,route_id,currency,starts_at)
    VALUES (2,1,'cost',1,'CNY',now()-interval '1 hour');
INSERT INTO rates VALUES (2,'image.out','base',1,.05,true);
UPDATE tariffs SET sealed=true WHERE id=2;
COMMIT;
