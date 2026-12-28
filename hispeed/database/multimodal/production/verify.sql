-- Database owner audit. Output contains counts only.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\ir _guard.sql
\ir _audit.sql
SET LOCAL ROLE hs_login_observer;
SELECT writer,family,count(*) AS total,count(*) FILTER (WHERE needs_review) AS review
FROM hs_mm_observe.media_requests GROUP BY 1,2 ORDER BY 1,2;
SELECT count(*) AS total,count(*) FILTER (WHERE NOT consistent) AS funds_review,
       count(*) FILTER (WHERE cost_state='review') AS cost_review,
       count(*) FILTER (WHERE cost_state='estimated') AS estimates,
       count(*) FILTER (WHERE cost_state IN ('missing','awaiting_sync')) AS unconfirmed
FROM hs_mm_observe.media_funds JOIN hs_mm_observe.media_channels USING(request_id,gt);
SELECT evidence,direction,modality,count(*) AS items FROM hs_mm_observe.media_items
GROUP BY 1,2,3 ORDER BY 1,2,3;
SELECT comparison,count(*) AS fields FROM hs_mm_observe.seedance_specs GROUP BY 1 ORDER BY 1;
DO $$
BEGIN
 IF EXISTS(
   SELECT request_id FROM hs_mm_observe.media_requests m
   LEFT JOIN hs_mm_observe.media_funds f USING(request_id,gt)
   LEFT JOIN hs_mm_observe.media_channels c USING(request_id,gt)
   GROUP BY request_id HAVING count(*)<>1 OR count(f.gt)<>1 OR count(c.gt)<>1
 ) THEN RAISE EXCEPTION 'Expected one summary per media generation'; END IF;
END $$;
COMMIT;
