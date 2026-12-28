-- Run once. No writes to business tables. Do not replace objects with the same name.
\set ON_ERROR_STOP on
BEGIN;
\ir _guard.sql
\ir _requests.sql
\ir _funds.sql
\ir _channels.sql
\ir _items.sql
\ir _seedance.sql
REVOKE ALL ON hs_mm_observe.media_requests,hs_mm_observe.media_funds,hs_mm_observe.media_channels,
 hs_mm_observe.media_items,hs_mm_observe.seedance_specs FROM PUBLIC;
GRANT SELECT ON hs_mm_observe.media_requests,hs_mm_observe.media_funds,hs_mm_observe.media_channels,
 hs_mm_observe.media_items,hs_mm_observe.seedance_specs TO hs_mm_observer;
\ir _audit.sql
COMMIT;
