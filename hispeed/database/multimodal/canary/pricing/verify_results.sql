-- One successful TTS and image delivery, one fully released, never submitted fault.
-- Add -v require_sync=on to require the separate provider balance job to have caught up.
\set ON_ERROR_STOP on
\if :{?require_sync}
\else
\set require_sync off
\endif
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\ir _target.sql
\ir _identity.sql
\ir _check.sql
WITH evidence AS (
    SELECT x.slot,s.quoted_points,t.cost_point,cr.amount,costs.cost_source,
           (q.id=g.id AND q.id=q.generation_id AND q.key_id=g.key_id
            AND g.application_id=x.application_id AND g.task_id=s.task_id
            AND t.user_id=x.user_id AND s.user_id=x.user_id AND t.id=s.task_id
            AND t.quoted_point=s.quoted_points AND s.quoted_points BETWEEN 1 AND x.limit_points
            AND s.charged_points=t.cost_point AND q.point_value_cny=0.01 AND s.point_value_cny=0.01
            AND ctrl.step='done' AND ctrl.lease_token IS NULL AND w.frozen_balance=0
            AND t.pricing_snapshot#>>'{hs_mm,capability}'=x.capability_id::text
            AND t.pricing_snapshot#>>'{hs_mm,tariff}'=x.sale_tariff_id::text
            AND t.pricing_snapshot#>>'{policy,point_value_cny}' IS NOT NULL
            AND (t.pricing_snapshot#>>'{policy,point_value_cny}')::numeric=0.01
            AND (t.pricing_snapshot#>>'{commercial,sale,multiplier}')::numeric=1.5
            AND ev.holds=1 AND ev.n=2 AND ev.net=-t.cost_point AND ev.frozen=0
            AND pt.holds=1 AND pt.net=-t.cost_point AND pt.n=1+(s.quoted_points>t.cost_point)::int
            AND CASE WHEN x.slot='fault' THEN
                s.state='released' AND t.status='failed' AND t.error_code='INTERNAL_FAULT' AND t.cost_point=0
                AND ev.releases=1 AND pt.refunds=1 AND a.id IS NULL AND t.provider_task_id IS NULL
                AND o.id IS NULL AND billed.request_id IS NULL AND rf.file_id IS NULL
                AND NOT EXISTS (SELECT FROM io_items WHERE request_id=q.id)
                AND (costs.task_id IS NULL OR (NOT costs.billable AND coalesce(costs.cost_cny,0)=0))
            ELSE
                s.state='captured' AND t.status='success' AND s.charged_points>0
                AND ev.captures=1 AND pt.adjustments=(s.quoted_points>t.cost_point)::int
                AND a.state='succeeded' AND a.upstream_id=t.provider_task_id
                AND a.attempt_no=1 AND a.route_id=x.route_id AND a.cost_tariff_id=x.cost_tariff_id
                AND cr.receipt_ref=h.account_id||'/'||a.upstream_id
                AND cr.amount>0 AND cr.currency='CNY' AND cr.fx_to_cny=1
                AND t.pricing_snapshot#>>'{settlement_result,cost_source}'='supplier_receipt'
                AND (t.pricing_snapshot#>>'{settlement_result,provider_cost_cny}')::numeric=cr.amount
                AND t.pricing_snapshot#>>'{settlement_result,cost_currency}'=cr.currency
                AND billed.side='cost' AND billed.tariff_id=a.cost_tariff_id AND billed.attempt_id=a.id
                AND billed.meter='supplier.units' AND billed.variant='base' AND billed.source='upstream'
                AND billed.amount=cr.amount AND billed.currency=cr.currency
                AND billed.evidence_ref=t.pricing_snapshot#>>'{hs_mm,proof}'
                AND s.calculated_points=ceil(cr.amount*1.5*100)
                AND s.charged_points=least(s.quoted_points,s.calculated_points)
                AND o.user_id=x.user_id AND o.file_id=rf.file_id AND o.output_type=x.slot
                AND fp.origin_generation_id=q.id AND fp.application_id=q.application_id AND fp.state='ready'
                AND f.status=1 AND f.user_id=x.user_id AND f.file_type=x.slot AND f.file_size>0 AND f.storage_type='oss'
                AND CASE x.slot WHEN 'audio' THEN EXISTS (SELECT FROM audio_usage au WHERE au.request_id=q.id
                     AND au.accepted_at=q.created_at AND au.duration_ms>0 AND au.sample_rate_hz>0)
                    ELSE EXISTS (SELECT FROM image_usage im WHERE im.request_id=q.id
                     AND im.accepted_at=q.created_at AND im.width_px>0 AND im.height_px>0) END
            END) IS TRUE AS valid,
           (CASE WHEN x.slot='fault' THEN costs.task_id IS NULL OR (NOT costs.billable AND costs.status='failed')
                 ELSE costs.billable AND costs.status='success' AND costs.cost_source='settled'
                   AND NOT costs.manual_override AND costs.cost_cny=cr.amount
                   AND costs.provider_request_id=a.upstream_id AND costs.provider_code='open_media_v1'
            END) IS TRUE AS synced
    FROM canary_slots x JOIN requests q USING(capability_id) JOIN open_generations g ON g.id=q.id
    JOIN reservations s ON s.request_id=q.id JOIN task_control ctrl ON ctrl.task_id=s.task_id
    JOIN generate_tasks t ON t.id=g.task_id JOIN user_point_accounts w ON w.user_id=x.user_id
    JOIN channels h ON h.id=x.channel_id
    LEFT JOIN attempts a ON a.request_id=q.id LEFT JOIN cost_receipts cr ON cr.attempt_id=a.id
    LEFT JOIN line_amounts billed ON billed.request_id=q.id AND billed.accepted_at=q.created_at
    LEFT JOIN generate_task_outputs o ON o.generation_task_pk=t.id LEFT JOIN files f ON f.id=o.file_id
    LEFT JOIN request_files rf ON rf.request_id=q.id AND rf.direction='out'
    LEFT JOIN file_policies fp ON fp.file_id=rf.file_id
    LEFT JOIN provider_balance_calls costs ON costs.task_id=t.task_id
    CROSS JOIN LATERAL (
        SELECT count(*) n, sum(delta_available) net, sum(delta_frozen) frozen,
               count(*) FILTER(WHERE action='hold' AND delta_frozen=t.quoted_point) holds,
               count(*) FILTER(WHERE action='release' AND delta_available=t.quoted_point) releases,
               count(*) FILTER(WHERE action='capture' AND delta_available=t.quoted_point-t.cost_point) captures
        FROM reservation_events WHERE request_id=q.id
    ) ev
    CROSS JOIN LATERAL (
        SELECT count(*) n, sum(change_amount) net,
               count(*) FILTER(WHERE transaction_type='task_cost' AND change_amount=-t.quoted_point) holds,
               count(*) FILTER(WHERE transaction_type='task_refund' AND change_amount=t.quoted_point) refunds,
               count(*) FILTER(WHERE transaction_type='task_adjustment'
                              AND change_amount=t.quoted_point-t.cost_point) adjustments
        FROM point_transactions WHERE user_id=x.user_id AND related_type='generate_task' AND related_id=t.id
    ) pt
)
SELECT coalesce(jsonb_agg(jsonb_build_object('slot',slot,'hold',quoted_points,'charged',cost_point,
              'purchase_cny',amount::text,'source',cost_source,'valid',valid,'sync_ok',synced)
              ORDER BY slot),'[]'::jsonb) AS report,
       count(*)=3 AND count(DISTINCT slot)=3 AND bool_and(valid) AND sum(cost_point)<=46
            AND (NOT :'require_sync'::boolean OR bool_and(synced))
            AND (SELECT count(*) FROM generate_tasks WHERE user_id=current_setting('hs_mm.canary_user')::bigint)=3
            AND (SELECT count(*) FROM open_generations WHERE application_id=current_setting('hs_mm.canary_app')::uuid)=3
       AS ok FROM evidence
\gset
\echo :report
\if :ok
\else
 DO $$ BEGIN RAISE EXCEPTION 'Review slot count, execution, media, ledger or provider sync'; END $$;
\endif
COMMIT;
