\set ON_ERROR_STOP on
BEGIN;
\ir ../canary/access/_guard.sql
SET LOCAL lock_timeout='1800ms';
SET LOCAL statement_timeout='30s';
DO $$
BEGIN
 IF to_regclass('hs_mm.rollout_plans') IS NULL OR EXISTS (SELECT FROM pg_roles WHERE rolname='hs_native_journal')
    OR EXISTS (SELECT FROM hidata_common.generate_tasks WHERE status IN ('pending','processing'))
 THEN RAISE EXCEPTION 'Expected rollout schema, drained GTs and unused role name'; END IF;
END $$;
\ir catalog.sql
CREATE ROLE hs_native_journal NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA hs_mm,hidata_common TO hs_native_journal;
GRANT SELECT ON hs_mm.capabilities,hs_mm.tariffs,hs_mm.ports,hs_mm.model_aliases,
 hs_mm.key_validity,hs_mm.key_policies,hs_mm.key_networks,hs_mm.key_models,
 hidata_common.open_model_publications,hidata_common.open_generations,hidata_common.open_applications,
 hidata_common.open_api_key_budgets,hidata_common.generate_tasks,hidata_common.point_transactions,
 hidata_common.user_point_accounts,hidata_common.user_subscriptions TO hs_native_journal;
GRANT SELECT(id,application_id,budget_id,active) ON hidata_common.open_api_keys TO hs_native_journal;
GRANT SELECT(id,status),UPDATE(updated_at) ON hidata_common.users TO hs_native_journal;
-- Column privilege required by the family gate's FOR SHARE, no policy edit statement.
GRANT UPDATE(mode) ON hs_mm.key_policies TO hs_native_journal;
GRANT SELECT(id,user_id,file_type) ON hidata_common.files TO hs_native_journal;
GRANT EXECUTE ON FUNCTION hs_mm.key_permits(uuid,uuid,bigint,inet,boolean),
 hs_mm.select_tariff(bigint,timestamptz,bigint,bigint) TO hs_native_journal;
GRANT SELECT,INSERT ON hs_mm.requests,hs_mm.reservations,hs_mm.reservation_events TO hs_native_journal;
GRANT UPDATE(state,calculated_points,charged_points,updated_at) ON hs_mm.reservations TO hs_native_journal;
-- Deferred checks execute under the session identity after the writing function returns.
-- Keep application roles out of hs_mm. The verifier has a fixed search_path and reads only.
ALTER FUNCTION hs_mm.check_reservation() SECURITY DEFINER;
ALTER FUNCTION hs_mm.check_reservation() OWNER TO hs_native_journal;
CREATE FUNCTION hs_mm.native_hold() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE
 t generate_tasks; cap bigint; pid bigint; tariff bigint; tier bigint; stamp timestamptz:=clock_timestamp();
 unit numeric; wallet user_point_accounts; tx point_transactions; factor numeric;
BEGIN
 IF TG_RELID<>'hidata_common.open_generations'::regclass THEN RAISE EXCEPTION 'Invalid origin'; END IF;
 IF NEW.snapshot ? 'hs_mm' OR NEW.task_id IS NULL OR NOT (NEW.snapshot ? 'release')
    OR OLD.snapshot ? 'release' THEN RETURN NULL; END IF;
 SELECT * INTO STRICT t FROM generate_tasks WHERE id=NEW.task_id;
 IF t.status NOT IN ('pending','processing') OR t.pricing_snapshot ? 'hs_mm' THEN RETURN NULL; END IF;
 SELECT c.id,p.id INTO cap,pid FROM open_model_publications p JOIN capabilities c ON p.id=c.publication_id
 WHERE p.model_id=t.model_id AND p.active_version=(NEW.snapshot->>'model_version')::integer
   AND c.version=p.active_version AND c.profile='native_tx_v1' AND c.enabled AND c.sealed
   AND (p.public_id=NEW.public_model OR EXISTS(SELECT FROM model_aliases m WHERE m.alias=NEW.public_model
                                                  AND m.enabled AND m.publication_id=p.id))
   AND (c.family<>'multimodal' OR EXISTS(
         SELECT FROM jsonb_array_elements(t.input_files) i JOIN files f ON f.id=(i->>'id')::bigint
           AND f.user_id=t.user_id WHERE c.operation='understand_'||f.file_type))
 ORDER BY c.id LIMIT 1;
 -- A new model version without a published mapping stays on the compatible writer.
 IF cap IS NULL THEN RETURN NULL; END IF;
 SELECT plan_id INTO tier FROM user_subscriptions WHERE user_id=t.user_id AND status='active'
      AND started_at<=stamp AND (expired_at IS NULL OR expired_at>stamp)
      ORDER BY started_at DESC,id DESC LIMIT 1;
 unit:=(t.pricing_snapshot#>>'{policy,point_value_cny}')::numeric;
 tariff:=select_tariff(cap,stamp,tier,NULL);
 SELECT multiplier INTO STRICT factor FROM tariffs WHERE id=tariff;
 IF (t.pricing_snapshot#>>'{commercial,sale,multiplier}')::numeric IS DISTINCT FROM factor
 THEN RAISE EXCEPTION 'Reconcile pinned release and locked sale price'; END IF;
 SELECT * INTO STRICT wallet FROM user_point_accounts WHERE user_id=t.user_id;
 IF t.quoted_point>0 THEN
     SELECT * INTO STRICT tx FROM point_transactions WHERE related_type='generate_task' AND related_id=t.id
         AND user_id=t.user_id AND transaction_type='task_cost' AND change_amount=-t.quoted_point;
     IF tx.balance_after<>wallet.balance OR wallet.frozen_balance<t.quoted_point
        OR tx.metadata->>'status' IS DISTINCT FROM 'frozen' THEN RAISE EXCEPTION 'Hold does not balance'; END IF;
 END IF;
 INSERT INTO requests(id,generation_id,application_id,user_id,key_id,capability_id,plan_id,sale_tariff_id,
                      point_value_cny,max_points,created_at)
 VALUES(NEW.id,NEW.id,NEW.application_id,t.user_id,NEW.key_id,cap,tier,tariff,unit,
        (NEW.snapshot->>'native_max_points')::bigint,stamp);
 INSERT INTO reservations(request_id,task_id,user_id,quoted_points,point_value_cny,created_at,hold_until)
 VALUES(NEW.id,t.id,t.user_id,t.quoted_point,unit,stamp,stamp+interval '72 hours');
 INSERT INTO reservation_events(request_id,action,transaction_id,delta_available,delta_frozen,
                                balance_after,frozen_after,recorded_at)
 VALUES(NEW.id,'hold',tx.id,-t.quoted_point,t.quoted_point,wallet.balance,wallet.frozen_balance,stamp);
 RETURN NULL;
END $$;
CREATE FUNCTION hs_mm.native_finish() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE
 r reservations; t generate_tasks; wallet user_point_accounts; tx point_transactions;
 action_name text; difference bigint; calc bigint; amount bigint; reason_code text;
BEGIN
 IF TG_RELID<>'hidata_common.generate_tasks'::regclass THEN RAISE EXCEPTION 'Invalid origin'; END IF;
 SELECT w.* INTO r FROM reservations w JOIN requests q ON q.id=w.request_id
    JOIN capabilities c ON c.id=q.capability_id AND c.profile='native_tx_v1'
    WHERE w.task_id=NEW.id AND w.state='held' FOR UPDATE OF w;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO STRICT t FROM generate_tasks WHERE id=NEW.id AND user_id=r.user_id;
 SELECT * INTO STRICT wallet FROM user_point_accounts WHERE user_id=t.user_id;
 IF t.status='success' THEN
    action_name:='capture';
    amount:=t.cost_point;
    calc:=coalesce((t.pricing_snapshot#>>'{settlement_result,calculated_point}')::bigint,amount);
 ELSIF t.status IN ('failed','cancelled') THEN
    action_name:='release'; amount:=0; reason_code:=t.status;
 ELSE RAISE EXCEPTION 'Expected a final GT'; END IF;
 difference:=r.quoted_points-amount;
 IF difference>0 THEN
    SELECT * INTO STRICT tx FROM point_transactions WHERE related_type='generate_task' AND related_id=t.id
       AND user_id=t.user_id AND transaction_type=CASE WHEN action_name='capture' THEN 'task_adjustment' ELSE 'task_refund' END
       AND change_amount=difference;
 END IF;
 UPDATE reservations SET state=CASE WHEN action_name='capture' THEN 'captured' ELSE 'released' END,
       calculated_points=calc,charged_points=amount,updated_at=clock_timestamp() WHERE request_id=r.request_id;
 INSERT INTO reservation_events(request_id,action,transaction_id,delta_available,delta_frozen,
                                balance_after,frozen_after,reason)
 VALUES(r.request_id,action_name,tx.id,difference,-r.quoted_points,
        coalesce(tx.balance_after,wallet.balance),wallet.frozen_balance,reason_code);
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION hs_mm.native_hold(),hs_mm.native_finish() FROM PUBLIC;
ALTER FUNCTION hs_mm.native_hold() OWNER TO hs_native_journal;
ALTER FUNCTION hs_mm.native_finish() OWNER TO hs_native_journal;
CREATE TRIGGER native_journal_start AFTER UPDATE OF snapshot ON hidata_common.open_generations
 FOR EACH ROW WHEN (NEW.task_id IS NOT NULL AND NEW.snapshot ? 'release' AND NOT (NEW.snapshot ? 'hs_mm'))
 EXECUTE FUNCTION hs_mm.native_hold();
-- Failure and cancellation write the GT before the refund. Check at transaction end.
CREATE CONSTRAINT TRIGGER native_journal_finish AFTER UPDATE OF status ON hidata_common.generate_tasks
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.status IN ('success','failed','cancelled')
 AND OLD.status IS DISTINCT FROM NEW.status AND NOT (NEW.pricing_snapshot ? 'hs_mm'))
 EXECUTE FUNCTION hs_mm.native_finish();
COMMIT;
