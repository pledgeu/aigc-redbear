-- Never set a password or open a new connection as part of the catalog installation.
DO $$
DECLARE n text; path text; r oid;
BEGIN
  FOREACH n IN ARRAY ARRAY['hs_login_api','hs_login_admin','hs_login_worker','hs_login_webhook',
                            'hs_login_maintenance','hs_login_pilot','hs_login_observer'] LOOP
    EXECUTE format('CREATE ROLE %I NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',n);
    SELECT oid INTO STRICT r FROM pg_roles WHERE rolname=n;
    EXECUTE format('COMMENT ON ROLE %I IS %L',n,format('hispeed/service/v1/%s/%s',current_database(),r));
    path := CASE n
      WHEN 'hs_login_pilot' THEN 'pg_catalog,hs_mm_access,hidata_common,pg_temp'
      WHEN 'hs_login_observer' THEN 'pg_catalog,hs_mm_observe,hs_mm_access,hs_mm,hidata_common,pg_temp'
      ELSE 'pg_catalog,hidata_common,hidata_ai,public,pg_temp'
    END;
    EXECUTE format('ALTER ROLE %I IN DATABASE %I SET search_path=%s',n,current_database(),path);
    IF n='hs_login_observer' THEN
      EXECUTE format('ALTER ROLE %I IN DATABASE %I SET default_transaction_read_only=on',n,current_database());
    END IF;
  END LOOP;
END $$;
GRANT hs_mm_pilot TO hs_login_pilot WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;
GRANT hs_mm_observer TO hs_login_observer WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;
