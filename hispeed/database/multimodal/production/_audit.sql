DO $$
DECLARE k text; id oid; a name;
BEGIN
 FOREACH k IN ARRAY ARRAY['media_requests','media_funds','media_channels','media_items','seedance_specs']
 LOOP
   SELECT c.oid INTO STRICT id
     FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
    WHERE n.nspname='hs_mm_observe' AND c.relname=k
      AND c.relkind='v' AND c.reloptions @> ARRAY['security_barrier=true']
      AND obj_description(c.oid,'pg_class')='hispeed/media-read/v1/'||k;
   IF NOT has_table_privilege('hs_login_observer',id,'SELECT')
      OR has_table_privilege('hs_login_observer',id,'INSERT,UPDATE,DELETE')
      OR EXISTS (SELECT FROM pg_attribute WHERE attrelid=id AND attnum>0
                   AND atttypid IN ('json'::regtype,'jsonb'::regtype,'bytea'::regtype))
   THEN RAISE EXCEPTION 'Unsafe observer projection: %',k; END IF;
   FOREACH a IN ARRAY ARRAY['hs_login_pilot','hs_login_api','hs_login_admin','hs_login_worker',
        'hs_login_maintenance','hs_login_webhook','hs_legacy_runtime']
   LOOP
     IF has_any_column_privilege(a,id,'SELECT,INSERT,UPDATE') OR has_table_privilege(a,id,'DELETE')
     THEN RAISE EXCEPTION 'Unexpected access: % / %',a,k; END IF;
   END LOOP;
 END LOOP;
END $$;
