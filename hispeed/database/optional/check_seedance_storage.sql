-- Same file_schema as installation. Run on a consistent primary snapshot.
-- Empty result expected. Includes unseen owners and redundant non-zero counters.
WITH actual AS (
    SELECT user_id, sum(file_size) AS used_bytes
    FROM :"file_schema".files
    WHERE user_id IS NOT NULL AND status IN (0, 1) AND file_size > 0
    GROUP BY user_id
)
SELECT user_id, coalesce(a.used_bytes, 0) AS file_bytes, coalesce(b.used_bytes, 0) AS tracked_bytes
FROM actual a FULL JOIN hispeed_capacity.storage_bytes b USING (user_id)
WHERE coalesce(a.used_bytes, 0) <> coalesce(b.used_bytes, 0);
