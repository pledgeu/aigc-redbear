-- Remove only this read model. Refuse unrelated objects or new dependents.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
\ir _audit.sql
DROP VIEW hs_mm_observe.seedance_specs,hs_mm_observe.media_items,hs_mm_observe.media_funds,
 hs_mm_observe.media_channels,hs_mm_observe.media_requests RESTRICT;
COMMIT;
