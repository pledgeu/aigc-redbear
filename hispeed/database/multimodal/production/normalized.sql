-- Additional disposable rehearsal. Explicit rollback; this file is never a deployment migration.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
DO $$
BEGIN
 IF current_database()<>'hsmm_canary' OR current_setting('listen_addresses')<>'' OR inet_server_addr() IS NOT NULL
  OR current_user<>'hsmm_stage_owner' OR (SELECT count(*) FROM generate_tasks)<>5
 THEN RAISE EXCEPTION 'Disposable private Django lab only'; END IF;
END $$;
INSERT INTO io_items
SELECT created_at,id,1,capability_id,'out','result','image' FROM requests WHERE id=md5('bridge104')::uuid;
INSERT INTO image_usage(accepted_at,request_id,item_no,width_px,height_px)
SELECT created_at,id,1,1024,768 FROM requests WHERE id=md5('bridge104')::uuid;
UPDATE provider_balance_calls SET provider_code='dreamkey' WHERE task_id='GT-lab-101';
UPDATE point_transactions SET change_amount=24 WHERE transaction_no='demo-adjust';
SET LOCAL ROLE hs_login_observer;
DO $$
BEGIN
 IF (SELECT count(*) FROM hs_mm_observe.media_items WHERE gt='GT-lab-104')<>1
    OR NOT EXISTS(SELECT FROM hs_mm_observe.media_items WHERE gt='GT-lab-104' AND evidence='hs_mm' AND width_px=1024)
    OR NOT EXISTS(SELECT FROM hs_mm_observe.media_channels WHERE gt='GT-lab-101' AND cost_state='review'
                   AND route_conflict AND actual_provider IS NULL)
    OR NOT EXISTS(SELECT FROM hs_mm_observe.media_funds WHERE gt='GT-lab-101' AND NOT consistent)
 THEN RAISE EXCEPTION 'Recheck duplicated usage, provider attribution or wallet consistency'; END IF;
END $$;
ROLLBACK;
