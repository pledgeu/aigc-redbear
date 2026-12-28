\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog,hs_mm_observe,pg_temp;
DO $$
BEGIN
 IF current_user<>'hs_login_observer' OR session_user<>current_user
    OR (SELECT count(*) FROM media_requests)<>4 OR EXISTS(SELECT FROM media_requests WHERE gt='GT-lab-102')
    OR NOT EXISTS (SELECT FROM media_requests WHERE gt='GT-lab-103' AND family='multimodal')
    OR EXISTS(SELECT FROM media_funds WHERE NOT consistent)
    OR NOT EXISTS(SELECT FROM media_funds WHERE gt='GT-lab-101' AND writer='original'
       AND funds_state='captured' AND net_debit_including_hold=283 AND adjustment_points=25)
    OR NOT EXISTS(SELECT FROM media_funds WHERE writer='hs_mm' AND funds_state='released' AND refund_points=13)
    OR NOT EXISTS(SELECT FROM media_funds WHERE writer='native_tx_v1' AND funds_state='held' AND held_now=7)
    OR NOT EXISTS(SELECT FROM media_channels WHERE gt='GT-lab-101' AND actual_provider='osprey'
        AND ledger_cny=1.7654 AND cost_state='estimated' AND declared_provider='dreamkey'
        AND upstream_id_matches AND NOT route_conflict AND receipt_cny IS NULL)
    OR NOT EXISTS(SELECT FROM media_items WHERE gt='GT-lab-103' AND direction='in'
                   AND modality='audio' AND duration_ms=4056)
    OR NOT EXISTS(SELECT FROM media_items WHERE gt='GT-lab-104' AND evidence='native_metadata' AND width_px=128)
    OR NOT EXISTS(SELECT FROM media_items WHERE gt='GT-lab-101' AND direction='out'
                   AND modality='video' AND duration_ms=4040 AND width_px=640)
    OR (SELECT count(*) FROM media_items WHERE gt='GT-lab-101')<>4
    OR NOT EXISTS(SELECT FROM seedance_specs WHERE param='duration' AND comparison='mismatch')
    OR NOT EXISTS(SELECT FROM seedance_specs WHERE param='seed' AND comparison='automatic')
    OR NOT EXISTS(SELECT FROM seedance_specs WHERE param='ratio' AND requested='adaptive'
                  AND returned='427:240' AND comparison='automatic')
    OR NOT EXISTS(SELECT FROM seedance_specs WHERE param='resolution' AND comparison='match')
    OR NOT EXISTS(SELECT FROM seedance_specs WHERE param='watermark' AND comparison='not_returned')
    OR EXISTS(SELECT FROM seedance_specs WHERE param='safety_identifier' AND (requested IS NOT NULL OR returned IS NOT NULL))
 THEN RAISE EXCEPTION 'Media observer assertion failed'; END IF;
END $$;
COMMIT;
