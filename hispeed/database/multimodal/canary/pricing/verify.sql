\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\ir _target.sql
\ir _identity.sql
\ir _check.sql
SELECT x.slot, x.enabled, x.expires_at, x.limit_points, c.profile,
       q.id IS NOT NULL AS admitted, a.id IS NOT NULL AS dispatched,
       t.status AS task, w.state AS funds, ctrl.step AS worker,
       t.quoted_point AS reserved, t.cost_point AS net_points,
       cr.amount AS supplier_cny
  FROM canary_slots x JOIN capabilities c ON c.id=x.capability_id
  LEFT JOIN requests q ON q.capability_id=c.id
  LEFT JOIN reservations w ON w.request_id=q.id
  LEFT JOIN generate_tasks t ON t.id=w.task_id
  LEFT JOIN task_control ctrl ON ctrl.task_id=t.id
  LEFT JOIN attempts a ON a.request_id=q.id
  LEFT JOIN cost_receipts cr ON cr.attempt_id=a.id ORDER BY x.slot;
COMMIT;
