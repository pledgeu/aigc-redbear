BEGIN;
CREATE TABLE hidata_common.personal_invitations (
    user_id bigint PRIMARY KEY REFERENCES hidata_common.users(id) ON DELETE CASCADE,
    code varchar(40) NOT NULL UNIQUE,
    inviter_id bigint REFERENCES hidata_common.users(id),
    CHECK (inviter_id <> user_id)
);
CREATE INDEX personal_invitations_inviter_idx ON hidata_common.personal_invitations(inviter_id);
COMMIT;
