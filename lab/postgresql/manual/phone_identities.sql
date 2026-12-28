-- MANUAL ONLY. Additive schema for current common model.users_model.PhoneIdentity.
-- Never run from application startup. Inspect target DB and backup first.
-- Existing table intentionally fails CREATE: verify it instead of replacing data.
-- No phone identity is inferred from editable user_profiles.phone.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(hashtext('hidata.phone-identities'));
DO $$
BEGIN
    IF current_database() <> 'app' THEN
        RAISE EXCEPTION 'Expected reviewed target database app, got %', current_database();
    END IF;
    IF to_regclass('hidata_common.users') IS NULL THEN
        RAISE EXCEPTION 'Required hidata_common.users table is absent';
    END IF;
END $$;
CREATE TABLE hidata_common.phone_identities (
    phone varchar(11) PRIMARY KEY,
    user_id bigint NOT NULL UNIQUE,
    credentials_initialized boolean NOT NULL DEFAULT false,
    verified_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT phone_identities_user_fk FOREIGN KEY (user_id)
        REFERENCES hidata_common.users(id) DEFERRABLE INITIALLY DEFERRED
);
COMMENT ON TABLE hidata_common.phone_identities IS
    'Verified phone login identity; editable profile phone is not verification evidence';
COMMIT;

-- Read-only verification; zero rows expected.
SELECT identity.phone, identity.user_id
FROM hidata_common.phone_identities AS identity
LEFT JOIN hidata_common.users AS owner ON owner.id = identity.user_id
WHERE owner.id IS NULL OR length(identity.phone) <> 11;
