-- Zero differences and zero invalid accounts required before switching reads.
SELECT count(*) FILTER (WHERE b.key_id IS NULL OR
    (coalesce(a.spent,0),coalesce(a.reserved,0),coalesce(a.invalid,0)) IS DISTINCT FROM
    (coalesce(b.spent,0),coalesce(b.reserved,0),coalesce(b.invalid,0))) AS mismatches,
    count(*) FILTER (WHERE a.invalid > 0 OR b.invalid > 0) AS invalid_keys
FROM hispeed_spend.source_totals a FULL JOIN hispeed_spend.by_key b USING(application_id,key_id);
