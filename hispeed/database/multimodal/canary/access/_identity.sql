DO $$
DECLARE r record; expected name; count_seen integer:=0;
BEGIN
  FOR r IN SELECT * FROM pg_roles WHERE rolname IN
    ('hs_login_api','hs_login_admin','hs_login_worker','hs_login_webhook','hs_login_maintenance','hs_login_pilot','hs_login_observer')
  LOOP
    count_seen:=count_seen+1;
    expected:=CASE r.rolname WHEN 'hs_login_pilot' THEN 'hs_mm_pilot' WHEN 'hs_login_observer' THEN 'hs_mm_observer' END;
    IF shobj_description(r.oid,'pg_authid') IS DISTINCT FROM format('hispeed/service/v1/%s/%s',current_database(),r.oid)
       OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR NOT r.rolinherit
       OR EXISTS(SELECT FROM pg_auth_members m WHERE m.roleid=r.oid)
       OR (SELECT count(*) FROM pg_auth_members m WHERE m.member=r.oid) <> (expected IS NOT NULL)::int
       OR (expected IS NOT NULL AND NOT EXISTS(
         SELECT FROM pg_auth_members m JOIN pg_roles g ON m.roleid=g.oid
         WHERE m.member=r.oid AND g.rolname=expected AND m.inherit_option AND NOT m.set_option AND NOT m.admin_option))
    THEN RAISE EXCEPTION 'Unknown or elevated service role %',r.rolname; END IF;
  END LOOP;
  IF count_seen<>7 THEN RAISE EXCEPTION 'Partial service role install'; END IF;
END $$;
