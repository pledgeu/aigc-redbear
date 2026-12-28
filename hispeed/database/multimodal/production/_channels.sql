-- Select at most one non-rejected attempt. Keep supplier receipts and the slower
-- provider ledger in different columns; never upgrade an estimate into a receipt.
CREATE VIEW hs_mm_observe.media_channels WITH (security_barrier=true) AS
WITH evidence AS (
 SELECT m.request_id,m.gt,m.public_model,m.status,
        CASE WHEN g.snapshot#>>'{release,provider_code}' ~ '^[A-Za-z0-9_.-]{1,64}$'
             THEN g.snapshot#>>'{release,provider_code}' END AS declared_provider,
        a.id AS attempt_id,a.attempt_no,a.channel_id,a.route_id,a.cost_tariff_id,a.state AS attempt_state,
        x.code AS channel_code, cp.code AS attempt_provider,
        (m.public_model IN ('dreamkey-seedance-2-5','doubao-seedance-2-5-260628')) AS seedance,
        t.result_summary#>>'{_provider_job,provider_state,seedance_channel}' AS checkpoint,
        t.result_summary#>>'{provider_metadata,seedance_channel}' AS returned,
        CASE WHEN t.result_summary->>'provider_name' ~ '^[A-Za-z0-9_.-]{1,64}$'
             THEN t.result_summary->>'provider_name' END AS result_provider,
        c.provider_code AS ledger_provider,c.cost_source AS ledger_source,c.status AS ledger_status,
        c.billable,c.manual_override,c.cost_cny AS ledger_cny,
        cr.currency AS receipt_currency,cr.amount AS receipt_amount,cr.amount*cr.fx_to_cny AS receipt_cny,
        CASE WHEN c.provider_request_id<>'' AND t.provider_task_id IS NOT NULL
             THEN c.provider_request_id=t.provider_task_id END AS upstream_id_matches,
        CASE WHEN a.upstream_id IS NOT NULL AND t.provider_task_id IS NOT NULL
             THEN a.upstream_id=t.provider_task_id END AS attempt_id_matches
 FROM hs_mm_observe.media_requests m
 JOIN hidata_common.generate_tasks t ON t.id=m.task_pk
 JOIN hidata_common.open_generations g ON g.id=m.request_id
 LEFT JOIN hs_mm.attempts a ON a.request_id=m.request_id AND a.state<>'rejected'
 LEFT JOIN hs_mm.channels x ON x.id=a.channel_id
 LEFT JOIN hidata_common.ai_providers cp ON cp.id=x.provider_id
 LEFT JOIN hs_mm.cost_receipts cr ON cr.attempt_id=a.id
 LEFT JOIN hidata_common.provider_balance_calls c ON c.task_id=m.gt
), traced AS (
 SELECT e.*,
   CASE WHEN seedance THEN
     CASE WHEN ch.n=1 AND ch.name IN ('osprey','dreamkey') THEN ch.name END
   ELSE coalesce(attempt_provider,result_provider,nullif(ledger_provider,'')) END AS resolved,
   seedance AND (ch.n>1 OR (ch.n=1 AND ch.name NOT IN ('osprey','dreamkey'))) AS route_conflict
 FROM evidence e
 LEFT JOIN LATERAL (
    SELECT count(DISTINCT name) n,min(name) name
    FROM unnest(ARRAY[checkpoint,returned,result_provider,attempt_provider,nullif(ledger_provider,'')]) s(name)
    WHERE name IS NOT NULL
 ) ch ON seedance
)
SELECT request_id,gt,declared_provider,resolved AS actual_provider,attempt_id,attempt_no,
       channel_id,channel_code,route_id,cost_tariff_id,attempt_state,route_conflict,
       ledger_provider,ledger_status,ledger_source,ledger_cny,receipt_currency,receipt_amount,receipt_cny,
       billable,manual_override,upstream_id_matches,attempt_id_matches,
       CASE WHEN route_conflict OR attempt_id_matches=false THEN 'review'
            WHEN manual_override THEN 'manual'
            WHEN ledger_status IS DISTINCT FROM status THEN 'awaiting_sync'
            WHEN NOT billable THEN 'not_billable'
            WHEN ledger_source='estimated' THEN 'estimated'
            WHEN receipt_cny IS NOT NULL AND receipt_cny IS DISTINCT FROM ledger_cny THEN 'review'
            WHEN ledger_source='settled' AND ledger_cny IS NOT NULL THEN 'settled'
            ELSE 'missing' END AS cost_state
FROM traced;
COMMENT ON VIEW hs_mm_observe.media_channels IS 'hispeed/media-read/v1/media_channels';
