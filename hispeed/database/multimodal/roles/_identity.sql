DO $$
DECLARE r record;
BEGIN
    IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime')) <> 3
       OR obj_description('hs_mm_observe'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed/access/v1/observe'
       OR obj_description('hs_mm_access'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed/access/v1/orm' THEN
        RAISE EXCEPTION 'Expected marked roles and view schemas';
    END IF;
    FOR r IN SELECT * FROM pg_roles WHERE rolname IN ('hs_mm_observer','hs_mm_pilot','hs_legacy_runtime')
    LOOP
        IF shobj_description(r.oid,'pg_authid') IS DISTINCT FROM format('hispeed/access/v1/%s/%s',current_database(),r.oid)
           OR r.rolsuper OR r.rolcanlogin OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls
           OR EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid)
        THEN RAISE EXCEPTION 'Unknown or elevated principal %',r.rolname; END IF;
    END LOOP;
END $$;
