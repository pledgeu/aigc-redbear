-- Standalone HiSpeed v1 only. Run during a local maintenance window.
-- Validation scans the wallet table. A conflict or invalid balance rolls the
-- whole change back. Never auto-correct customer balances or ledger entries.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';
DO $guard$
DECLARE
    existing_check text;
BEGIN
    IF to_regclass('public.hispeed_schema_version') IS NULL THEN
        RAISE EXCEPTION 'Standalone HiSpeed schema marker required';
    END IF;
    IF (SELECT array_agg(version) FROM public.hispeed_schema_version)
        IS DISTINCT FROM ARRAY[1] THEN
        RAISE EXCEPTION 'Expected standalone HiSpeed schema v1';
    END IF;

    LOCK TABLE hidata_common.user_point_accounts IN ACCESS EXCLUSIVE MODE;
    SELECT pg_get_expr(conbin, conrelid) INTO existing_check
    FROM pg_constraint
    WHERE conrelid = 'hidata_common.user_point_accounts'::regclass
        AND conname = 'ck_hispeed_wallet_nonnegative';

    IF NOT FOUND THEN
        ALTER TABLE hidata_common.user_point_accounts
            ADD CONSTRAINT ck_hispeed_wallet_nonnegative
            CHECK (balance >= 0 AND frozen_balance >= 0);
    ELSIF existing_check IS DISTINCT FROM '((balance >= 0) AND (frozen_balance >= 0))' THEN
        RAISE EXCEPTION 'Conflicting wallet constraint. Review the schema manually';
    ELSE
        ALTER TABLE hidata_common.user_point_accounts
            VALIDATE CONSTRAINT ck_hispeed_wallet_nonnegative;
    END IF;
END;
$guard$;
COMMIT;
