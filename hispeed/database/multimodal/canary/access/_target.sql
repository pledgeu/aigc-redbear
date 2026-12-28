\ir ../../roles/_target.sql
DO $$
BEGIN
  IF current_database() NOT IN ('hispeed','hsmm_canary')
    OR (current_database()='hsmm_canary' AND (inet_client_addr() IS NOT NULL OR current_setting('listen_addresses')<>''))
    OR NOT pg_try_advisory_xact_lock(hashtext('hispeed.service.roles'),hashtext('v1'))
    OR NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)
  THEN RAISE EXCEPTION 'Dedicated owner session and standalone target required'; END IF;
END $$;
