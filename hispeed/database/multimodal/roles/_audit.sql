\ir _identity.sql
DO $$
DECLARE r name;
BEGIN
    FOREACH r IN ARRAY ARRAY['hs_mm_observer','hs_mm_pilot','hs_legacy_runtime']
    LOOP
        IF has_database_privilege(r,current_database(),'CREATE')
           OR EXISTS (SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg\_%'
                      AND has_schema_privilege(r,n.oid,'CREATE'))
           OR NOT has_schema_privilege(r,'hidata_common','USAGE')
           OR EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
                      WHERE n.nspname IN ('public','hidata_common','hidata_ai','hs_mm','hs_mm_access','hs_mm_observe')
                        AND c.relkind IN ('r','v','m','p','f')
                        AND (has_table_privilege(r,c.oid,'TRUNCATE,TRIGGER,REFERENCES')
                          OR has_any_column_privilege(r,c.oid,'REFERENCES')
                          OR (r='hs_mm_observer' AND (has_any_column_privilege(r,c.oid,'INSERT,UPDATE')
                             OR has_table_privilege(r,c.oid,'DELETE')))
                          OR (r='hs_mm_pilot' AND has_table_privilege(r,c.oid,'DELETE'))
                          OR (r='hs_legacy_runtime' AND has_table_privilege(r,c.oid,'DELETE') AND NOT (
                              n.nspname='hidata_common' AND c.relname IN ('auth_sessions','login_guards','generate_task_outputs')
                          ))))
           OR has_function_privilege(r,'hs_mm.prepare_month(date)','EXECUTE')
           OR has_function_privilege(r,'hs_mm.refresh_day(date)','EXECUTE')
        THEN RAISE EXCEPTION 'Unexpected DDL, write or maintenance access for %',r; END IF;
        IF r='hs_legacy_runtime' THEN
            IF has_schema_privilege(r,'hs_mm','USAGE') OR has_schema_privilege(r,'hs_mm_access','USAGE')
               OR has_schema_privilege(r,'hs_mm_observe','USAGE')
               OR NOT has_column_privilege(r,'hidata_common.open_api_keys','digest','SELECT')
               OR NOT has_table_privilege(r,'hidata_common.generate_tasks','INSERT')
               OR NOT has_table_privilege(r,'hidata_common.generate_task_outputs','DELETE')
               OR has_any_column_privilege(r,'hidata_common.operation_logs','UPDATE')
            THEN RAISE EXCEPTION 'Unexpected legacy access'; END IF;
            IF to_regclass('hidata_common.user_assets') IS NULL THEN
                IF obj_description('public.hispeed_schema_version'::regclass,'pg_class')
                   IS DISTINCT FROM 'Disposable hsmm_lab fixture only. Never serve traffic.'
                THEN RAISE EXCEPTION 'Legacy generation requires user_assets'; END IF;
            ELSIF NOT has_table_privilege(r,'hidata_common.user_assets','SELECT')
               OR NOT has_table_privilege(r,'hidata_common.user_assets','INSERT')
               OR has_any_column_privilege(r,'hidata_common.user_assets','UPDATE') THEN
                RAISE EXCEPTION 'Unexpected legacy asset access';
            END IF;
        ELSE
            IF NOT has_schema_privilege(r,'hs_mm','USAGE') OR NOT has_schema_privilege(r,'hs_mm_access','USAGE')
               OR NOT has_function_privilege(r,'hs_mm.key_permits(uuid,uuid,bigint,inet,boolean)','EXECUTE')
               OR NOT has_table_privilege(r,'hs_mm_access.system_configs','SELECT')
               OR has_column_privilege(r,'hidata_common.users','password_hash','SELECT')
               OR has_column_privilege(r,'hidata_common.open_api_keys','digest','SELECT')
               OR has_column_privilege(r,'hidata_common.ai_providers','config','SELECT')
               OR has_column_privilege(r,'hidata_common.open_image_connections','encrypted_key','SELECT')
               OR has_column_privilege(r,'hidata_common.open_media_connections','encrypted_key','SELECT')
               OR has_column_privilege(r,'hidata_common.open_webhook_configs','encrypted_key','SELECT')
               OR has_column_privilege(r,'hs_mm.channels','ciphertext','SELECT')
               OR has_any_column_privilege(r,'hidata_common.system_configs','SELECT,INSERT,UPDATE')
               OR has_any_column_privilege(r,'hidata_common.auth_sessions','SELECT,INSERT,UPDATE')
               OR has_any_column_privilege(r,'hidata_common.payments','SELECT,INSERT,UPDATE')
               OR has_any_column_privilege(r,'hs_mm.tariffs','INSERT,UPDATE')
               OR has_any_column_privilege(r,'hs_mm.routes','INSERT,UPDATE')
               OR has_any_column_privilege(r,'hs_mm.audit_events','UPDATE')
               OR has_any_column_privilege(r,'hs_mm.reservation_events','UPDATE')
               OR has_column_privilege(r,'hidata_common.point_transactions','change_amount','UPDATE')
            THEN RAISE EXCEPTION 'Unexpected credential, admin or ledger access for %',r; END IF;
        END IF;
    END LOOP;
    IF has_any_column_privilege('hs_mm_observer','hidata_common.user_point_accounts','SELECT')
       OR has_column_privilege('hs_mm_observer','hidata_common.users','account','SELECT')
       OR NOT has_table_privilege('hs_mm_observer','hs_mm_observe.users','SELECT')
       OR has_column_privilege('hs_mm_observer','hidata_common.generate_tasks','prompt','SELECT')
       OR has_column_privilege('hs_mm_observer','hidata_common.generate_tasks','result_summary','SELECT')
       OR has_column_privilege('hs_mm_observer','hidata_common.open_generations','snapshot','SELECT')
       OR NOT has_table_privilege('hs_mm_observer','hs_mm_observe.generate_tasks','SELECT')
       OR has_function_privilege('hs_mm_observer','hs_mm.apply_wallet(uuid,text,bigint,text)','EXECUTE')
       OR NOT has_function_privilege('hs_mm_pilot','hs_mm.apply_wallet(uuid,text,bigint,text)','EXECUTE')
       OR NOT has_function_privilege('hs_mm_pilot','hs_mm.claim_task(bigint,bigint,integer)','EXECUTE')
       OR NOT has_table_privilege('hs_mm_pilot','hs_mm.requests','INSERT')
       OR NOT has_column_privilege('hs_mm_pilot','hidata_common.user_point_accounts','frozen_balance','UPDATE')
    THEN RAISE EXCEPTION 'Unexpected observer or pilot access'; END IF;
END $$;

SELECT r.rolname, r.rolcanlogin, r.rolsuper,
       (SELECT count(*) FROM pg_auth_members m WHERE m.roleid=r.oid) AS members,
       has_schema_privilege(r.oid,'hs_mm','USAGE') AS mm,
       has_column_privilege(r.oid,'hidata_common.user_point_accounts','balance','UPDATE') AS wallet_write
FROM pg_roles r WHERE r.rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime') ORDER BY r.rolname;
