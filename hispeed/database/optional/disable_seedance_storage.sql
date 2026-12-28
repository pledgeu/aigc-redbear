-- Disable readers and drain writers BEFORE removing tracking. Keep both tables
-- intact for reconciliation. Reinstall requires a fresh backfill, never reuse.
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE :"file_schema".files IN SHARE ROW EXCLUSIVE MODE;
DROP TRIGGER hs_storage_reset ON :"file_schema".files;
DROP TRIGGER hs_storage_change ON :"file_schema".files;
ALTER SCHEMA hispeed_capacity RENAME TO hispeed_capacity_retired;
COMMIT;
