-- 模拟导出校验已完成、写入停止后，在可回滚事务中演练分区摘除。
-- 只运行于隔离实例。正式摘除应另行审查，避免切断冻结和未回款任务的证据链。
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL lock_timeout='2s';
SET LOCAL plpgsql.check_asserts=on;
DO $$
DECLARE suffix text:=to_char(now(),'YYYYMM'); t text; q uuid:=md5('archived')::uuid; n bigint;
BEGIN
 IF current_database() !~ '^hsmm_lab_' OR obj_description('public.hispeed_schema_version'::regclass,'pg_class')
    IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.' THEN RAISE EXCEPTION 'Lab only'; END IF;
 INSERT INTO requests(id,application_id,user_id,capability_id,sale_tariff_id,point_value_cny,created_at)
 VALUES(q,'00000000-0000-0000-0000-000000000001',1,1,1,.01,now());
 INSERT INTO io_items VALUES(now(),q,1,1,'out','result','image');
 INSERT INTO image_usage(accepted_at,request_id,item_no,width_px,height_px) VALUES(now(),q,1,640,480);
 -- 按依赖顺序先摘除专属明细。摘除的副本仍可能有到在线父表的外键。
 FOREACH t IN ARRAY ARRAY['image_usage','audio_usage','video_usage','bill_lines','http_logs'] LOOP
    EXECUTE format('ALTER TABLE hs_mm.%I DETACH PARTITION hs_mm.%I',t,t||'_'||suffix);
 END LOOP;
 EXECUTE format('SELECT count(*) FROM hs_mm.%I','image_usage_'||suffix) INTO n;
 ASSERT n=1 AND NOT EXISTS(SELECT FROM image_usage WHERE request_id=q);
 -- 只在已摘下的副本重定向外键到同月 io_items，保留归档内约束。
 FOREACH t IN ARRAY ARRAY['image_usage','audio_usage','video_usage'] LOOP
    DECLARE fk name; BEGIN
      SELECT conname INTO STRICT fk FROM pg_constraint WHERE conrelid=to_regclass('hs_mm.'||t||'_'||suffix)
         AND contype='f' AND confrelid='hs_mm.io_items'::regclass AND conparentid=0;
      EXECUTE format('ALTER TABLE hs_mm.%I DROP CONSTRAINT %I, ADD FOREIGN KEY(request_id,accepted_at,item_no,modality) REFERENCES hs_mm.%I(request_id,accepted_at,item_no,modality)',
                     t||'_'||suffix,fk,'io_items_'||suffix);
    END;
 END LOOP;
 EXECUTE format('ALTER TABLE hs_mm.io_items DETACH PARTITION hs_mm.%I','io_items_'||suffix);
 ASSERT NOT EXISTS(SELECT FROM io_items WHERE request_id=q);
END $$;
ROLLBACK;
