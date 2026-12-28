\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\ir ../canary/access/_guard.sql
SET LOCAL search_path=pg_catalog,hs_mm,hidata_common,pg_temp;
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles owner_role WHERE rolname='hs_native_journal' AND NOT rolcanlogin AND NOT rolsuper
    AND NOT rolcreaterole AND NOT rolbypassrls
    AND NOT EXISTS(SELECT FROM pg_auth_members WHERE roleid=owner_role.oid OR member=owner_role.oid))
    OR (SELECT count(*) FROM pg_proc WHERE oid IN ('hs_mm.native_hold()'::regprocedure,
       'hs_mm.native_finish()'::regprocedure,'hs_mm.check_reservation()'::regprocedure)
       AND prosecdef AND proowner='hs_native_journal'::regrole
       AND NOT has_function_privilege('public',oid,'execute'))<>3
    OR (SELECT count(*) FROM pg_trigger WHERE tgenabled='O' AND
          ((tgrelid='hidata_common.open_generations'::regclass AND tgname='native_journal_start'
              AND tgfoid='hs_mm.native_hold()'::regprocedure)
          OR (tgrelid='hidata_common.generate_tasks'::regclass AND tgname='native_journal_finish'
              AND tgfoid='hs_mm.native_finish()'::regprocedure AND tgdeferrable AND tginitdeferred)))<>2
    OR EXISTS(SELECT FROM requests q JOIN capabilities c ON c.id=q.capability_id
          LEFT JOIN reservations w ON w.request_id=q.id
          LEFT JOIN hs_mm_observe.media_funds f ON f.request_id=q.id
          WHERE c.profile='native_tx_v1' AND (w.task_id IS NULL OR f.consistent IS DISTINCT FROM true
           OR q.max_points < w.quoted_points OR w.charged_points>w.quoted_points
           OR EXISTS(SELECT FROM task_control tc WHERE tc.task_id=w.task_id)
           OR EXISTS(SELECT FROM attempts a WHERE a.request_id=q.id)
           OR (SELECT count(*) FROM reservation_events e WHERE e.request_id=q.id) <>
              CASE w.state WHEN 'held' THEN 1 WHEN 'refunded' THEN 3 ELSE 2 END))
 THEN RAISE EXCEPTION 'Check native journal privileges, execution owner or settlement'; END IF;
END $$;
SELECT r.state,count(*),sum(r.quoted_points),sum(r.charged_points)
 FROM reservations r JOIN requests q ON q.id=r.request_id JOIN capabilities c ON c.id=q.capability_id
 WHERE c.profile='native_tx_v1' GROUP BY r.state ORDER BY 1;
COMMIT;
