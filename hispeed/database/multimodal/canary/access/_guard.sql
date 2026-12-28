\ir _target.sql
\ir ../../roles/_guard.sql
DO $$
BEGIN
  IF (SELECT count(*) FROM pg_class WHERE relnamespace='hidata_common'::regnamespace AND relkind='r') <> 45
     OR to_regclass('hidata_common.user_assets') IS NULL
     OR to_regclass('hidata_common.personal_invitations') IS NULL
     OR to_regclass('hidata_common.referral_coupons') IS NULL
  THEN RAISE EXCEPTION 'Expected a full Django standalone v1 database'; END IF;
END $$;
