-- Never sum a reservation and its mirrored point_transactions as separate charges.
-- Unknown/inconsistent postings are visible as review. Zero-price orders need no postings.
CREATE VIEW hs_mm_observe.media_funds WITH (security_barrier=true) AS
WITH flow AS (
 SELECT m.request_id,m.gt,m.writer,m.status,m.quoted_points,m.charged_points,
        r.state AS reservation_state,r.charged_points AS captured_history,
        coalesce(-p.change_amount,0) AS hold_points,coalesce(a.change_amount,0) AS adjustment_points,
        coalesce(f.change_amount,0) AS refund_points,
        CASE WHEN r.request_id IS NOT NULL THEN r.state
             WHEN m.quoted_points=0 AND p.id IS NULL THEN 'free'
             WHEN p.metadata->>'status'='settled' THEN 'captured'
             WHEN p.metadata->>'status'='refunded' THEN 'released'
             WHEN p.id IS NOT NULL AND coalesce(p.metadata->>'status','frozen')='frozen' THEN 'held'
             ELSE 'unknown' END AS funds_state,
        CASE WHEN r.request_id IS NOT NULL THEN r.task_id=t.id AND r.user_id=t.user_id
                   AND r.quoted_points=t.quoted_point AND r.charged_points=CASE WHEN r.state='refunded'
                   THEN f.change_amount ELSE t.cost_point END AND m.writer IN ('hs_mm','native_tx_v1')
             ELSE m.writer='original' END AS binding_ok
 FROM hs_mm_observe.media_requests m JOIN hidata_common.generate_tasks t ON t.id=m.task_pk
 LEFT JOIN hs_mm.reservations r ON r.request_id=m.request_id
 LEFT JOIN hidata_common.point_transactions p
   ON p.user_id=t.user_id AND p.related_type='generate_task' AND p.related_id=t.id AND p.transaction_type='task_cost'
 LEFT JOIN hidata_common.point_transactions a
   ON a.user_id=t.user_id AND a.related_type='generate_task' AND a.related_id=t.id AND a.transaction_type='task_adjustment'
 LEFT JOIN hidata_common.point_transactions f
   ON f.user_id=t.user_id AND f.related_type='generate_task' AND f.related_id=t.id AND f.transaction_type='task_refund'
)
SELECT request_id,gt,writer,status,quoted_points,charged_points,funds_state,hold_points,adjustment_points,
       refund_points,CASE WHEN funds_state='held' THEN hold_points WHEN funds_state<>'unknown' THEN 0 END AS held_now,
       hold_points::numeric-adjustment_points-refund_points AS net_debit_including_hold,
       (binding_ok AND hold_points=quoted_points AND
          hold_points::numeric-adjustment_points-refund_points=CASE WHEN funds_state='held' THEN hold_points ELSE charged_points END
          AND CASE funds_state
                WHEN 'free' THEN charged_points=0 AND adjustment_points=0 AND refund_points=0
                WHEN 'held' THEN status IN ('pending','processing') AND charged_points=0 AND adjustment_points=0 AND refund_points=0
                WHEN 'captured' THEN status='success' AND refund_points=0 AND charged_points BETWEEN 0 AND hold_points
                WHEN 'released' THEN status IN ('failed','cancelled') AND charged_points=0 AND adjustment_points=0
                     AND refund_points=hold_points
                WHEN 'refunded' THEN status IN ('failed','cancelled') AND charged_points=0 AND refund_points=captured_history
                ELSE false END) IS TRUE AS consistent
FROM flow;
COMMENT ON VIEW hs_mm_observe.media_funds IS 'hispeed/media-read/v1/media_funds';
