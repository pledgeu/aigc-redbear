-- Read-only postcondition for isolated pilot orders, including captures later fully refunded.
-- Does not touch the original provider_balance_calls or require an administrative login.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
SET LOCAL statement_timeout='10s';
SET LOCAL lock_timeout='2s';
WITH checked AS (
    SELECT r.request_id,r.state,r.charged_points,t.cost_point,receipt.amount,
        (q.id=q.generation_id AND q.user_id=t.user_id AND r.task_id=g.task_id
         AND q.application_id=g.application_id AND q.key_id IS NOT DISTINCT FROM g.key_id
         AND c.family IN ('image','audio') AND c.profile='verify_single_v1'
         AND c.version=(g.snapshot#>>'{release,version}')::int
         AND c.id=(t.pricing_snapshot#>>'{hs_mm,capability}')::bigint
         AND sale.id=hs_mm.select_tariff(c.id,q.created_at,q.plan_id,NULL)
         AND sale.id=(t.pricing_snapshot#>>'{hs_mm,tariff}')::bigint
         AND sale.multiplier=(t.pricing_snapshot#>>'{commercial,sale,multiplier}')::numeric
         AND sale.multiplier BETWEEN 0.01 AND 100
         AND a.cost_tariff_id=hs_mm.select_tariff(c.id,a.started_at,NULL,a.route_id)
         AND split_part(receipt.receipt_ref,'/',1)=ch.account_id::text
         AND receipt.amount>0 AND receipt.currency='CNY' AND receipt.fx_to_cny=1
         AND t.pricing_snapshot#>>'{settlement_result,cost_source}'='supplier_receipt'
         AND t.pricing_snapshot#>>'{settlement_result,cost_currency}'=receipt.currency
         AND (t.pricing_snapshot#>>'{settlement_result,provider_cost_cny}')::numeric=receipt.amount
         AND l.attempt_id=a.id AND l.tariff_id=a.cost_tariff_id AND l.side='cost'
         AND l.meter='supplier.units' AND l.variant='base' AND l.source='upstream'
         AND l.step=1 AND l.unit_price=0.000001 AND l.amount=receipt.amount AND l.currency=receipt.currency
         AND l.evidence_ref=t.pricing_snapshot#>>'{hs_mm,proof}'
         AND r.quoted_points=t.quoted_point AND r.point_value_cny=q.point_value_cny
         AND r.calculated_points=div(receipt.amount*sale.multiplier,q.point_value_cny)
               + CASE WHEN mod(receipt.amount*sale.multiplier,q.point_value_cny)=0 THEN 0 ELSE 1 END
         AND r.charged_points=least(r.calculated_points,r.quoted_points)
         AND CASE WHEN r.state='captured' THEN t.status='success' AND t.cost_point=r.charged_points
                  ELSE t.status='failed' AND t.cost_point=0 END
        ) IS TRUE AS matches
    FROM hs_mm.reservations r
    JOIN hs_mm.requests q ON q.id=r.request_id
    JOIN hs_mm.capabilities c ON c.id=q.capability_id
    JOIN hs_mm.tariffs sale ON sale.id=q.sale_tariff_id
    JOIN hidata_common.generate_tasks t ON t.id=r.task_id
    LEFT JOIN hidata_common.open_generations g ON g.id=q.generation_id
    LEFT JOIN hs_mm.attempts a ON a.request_id=q.id AND a.state='succeeded'
    LEFT JOIN hs_mm.channels ch ON ch.id=a.channel_id
    LEFT JOIN hs_mm.cost_receipts receipt ON receipt.attempt_id=a.id
    LEFT JOIN hs_mm.line_amounts l ON l.request_id=q.id AND l.accepted_at=q.created_at
    WHERE r.state IN ('captured','refunded')
)
SELECT jsonb_build_object('captures',count(DISTINCT request_id),'rows',count(*),
           'refunded',count(*) FILTER(WHERE state='refunded'),
           'inconsistent',count(*) FILTER(WHERE NOT matches),
           'captured_points',sum(charged_points),'net_points',sum(cost_point),
           'procurement_cny',sum(amount)::text) AS capture_summary,
       count(*)>0 AND count(*)=count(DISTINCT request_id) AND bool_and(matches) AS captures_ok
FROM checked
\gset
\if :captures_ok
    \echo :capture_summary
\else
    DO $$ BEGIN RAISE EXCEPTION 'Missing or inconsistent capture, tariff, receipt or micro-CNY line'; END $$;
\endif
COMMIT;
