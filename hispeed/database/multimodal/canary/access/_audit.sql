\ir _identity.sql
DO $$
DECLARE s name; r oid;
BEGIN
  FOREACH s IN ARRAY ARRAY['hs_login_api','hs_login_admin','hs_login_worker','hs_login_maintenance',
                            'hs_login_webhook','hs_login_pilot','hs_login_observer'] LOOP
    SELECT oid INTO STRICT r FROM pg_roles WHERE rolname=s;
    IF NOT has_database_privilege(r,current_database(),'CONNECT')
       OR has_database_privilege(r,current_database(),'CREATE')
       OR NOT has_schema_privilege(r,'hidata_common','USAGE')
       OR EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg\_%' AND has_schema_privilege(r,n.oid,'CREATE'))
       OR EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
            WHERE n.nspname IN ('public','hidata_common','hidata_ai','hs_mm','hs_mm_access','hs_mm_observe')
              AND c.relkind IN ('r','v','m','p','f')
              AND (has_table_privilege(r,c.oid,'TRUNCATE,TRIGGER,REFERENCES') OR has_any_column_privilege(r,c.oid,'REFERENCES')
               OR (s='hs_login_observer' AND has_any_column_privilege(r,c.oid,'INSERT,UPDATE'))
               OR (has_table_privilege(r,c.oid,'DELETE') AND NOT (n.nspname='hidata_common' AND (
                   (s IN ('hs_login_api','hs_login_admin') AND c.relname IN ('auth_sessions','login_guards'))
                   OR (s IN ('hs_login_api','hs_login_worker') AND c.relname='files')
                   OR (s='hs_login_api' AND c.relname='open_application_files')
                   OR (s='hs_login_worker' AND c.relname='generate_task_outputs'))))))
       OR has_column_privilege(r,'hidata_common.point_transactions','change_amount','UPDATE')
       OR has_any_column_privilege(r,'hidata_common.operation_logs','UPDATE')
       OR has_any_column_privilege(r,'hidata_common.provider_balance_transactions','UPDATE')
       OR has_any_column_privilege(r,'hs_mm.reservation_events','UPDATE')
       OR has_any_column_privilege(r,'hs_mm.tariffs','INSERT,UPDATE')
       OR has_any_column_privilege(r,'hs_mm.routes','INSERT,UPDATE')
       OR has_function_privilege(r,'hs_mm.prepare_month(date)','EXECUTE')
       OR has_function_privilege(r,'hs_mm.refresh_day(date)','EXECUTE')
       OR has_schema_privilege(r,'hs_mm','USAGE') <> (s IN ('hs_login_pilot','hs_login_observer'))
       OR has_function_privilege(r,'hs_mm.apply_wallet(uuid,text,bigint,text)','EXECUTE') <> (s='hs_login_pilot')
       OR has_column_privilege(r,'hidata_common.open_media_connections','encrypted_key','SELECT')
               <> (s IN ('hs_login_api','hs_login_worker','hs_login_admin'))
       OR has_column_privilege(r,'hidata_common.user_point_accounts','balance','UPDATE')
               <> (s NOT IN ('hs_login_observer','hs_login_webhook'))
       OR has_any_column_privilege(r,'hidata_common.payments','INSERT,UPDATE')
               <> (s IN ('hs_login_admin','hs_login_api'))
       OR has_any_column_privilege(r,'hidata_common.provider_balance_calls','INSERT,UPDATE')
               <> (s IN ('hs_login_admin','hs_login_maintenance'))
       OR has_column_privilege(r,'hidata_common.system_configs','config_value','UPDATE') <> (s='hs_login_admin')
       OR has_table_privilege(r,'hidata_common.user_assets','INSERT') <> (s IN ('hs_login_worker','hs_login_pilot'))
       OR has_column_privilege(r,'hidata_common.files','checksum','UPDATE') <> (s='hs_login_api')
       OR has_table_privilege(r,'hidata_common.generate_task_outputs','DELETE') <> (s='hs_login_worker')
       OR has_column_privilege(r,'hidata_common.open_webhook_configs','encrypted_key','SELECT')
               <> (s IN ('hs_login_admin','hs_login_api','hs_login_webhook'))
       OR has_column_privilege(r,'hidata_common.auth_sessions','refresh_token_hash','SELECT')
               <> (s IN ('hs_login_admin','hs_login_api'))
       OR (s IN ('hs_login_observer','hs_login_pilot') AND (
           has_column_privilege(r,'hidata_common.users','password_hash','SELECT')
           OR has_column_privilege(r,'hidata_common.ai_providers','config','SELECT')
           OR has_column_privilege(r,'hidata_common.open_api_keys','digest','SELECT')
           OR has_column_privilege(r,'hs_mm.channels','ciphertext','SELECT')
           OR NOT has_column_privilege(r,'hidata_common.open_media_connections','base_url','SELECT')
           OR NOT has_column_privilege(r,'hs_mm.channels','secret_ref','SELECT')
           OR NOT has_column_privilege(r,'hs_mm.channels','endpoint','SELECT')))
    THEN RAISE EXCEPTION 'Review service access for %',s; END IF;
  END LOOP;
END $$;
SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolbypassrls,
       has_schema_privilege(oid,'hs_mm','USAGE') AS mm,
       has_column_privilege(oid,'hidata_common.user_point_accounts','balance','UPDATE') AS wallet,
       has_column_privilege(oid,'hidata_common.open_media_connections','encrypted_key','SELECT') AS connector
FROM pg_roles WHERE rolname IN
    ('hs_login_api','hs_login_admin','hs_login_worker','hs_login_webhook','hs_login_maintenance','hs_login_pilot','hs_login_observer')
ORDER BY rolname;
