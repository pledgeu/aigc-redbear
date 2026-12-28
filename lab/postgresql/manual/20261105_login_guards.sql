BEGIN;
CREATE TABLE IF NOT EXISTS hidata_common.login_guards (
    key varchar(80) PRIMARY KEY,
    failures integer NOT NULL DEFAULT 0 CHECK (failures >= 0),
    cooldown_until timestamptz,
    locked boolean NOT NULL DEFAULT false
);
COMMIT;
