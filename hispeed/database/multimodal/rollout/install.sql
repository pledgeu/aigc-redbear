-- Separate migration. No default rollout, no grant to current clients.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
DO $$
BEGIN
 IF current_database()<>current_setting('hs_mm.rollout_database', true)
    OR current_setting('hs_mm.rollout_database', true) IS NULL
    OR obj_description('hs_mm'::regnamespace,'pg_namespace') IS DISTINCT FROM 'hispeed-multimodal-v1'
    OR to_regprocedure('hs_mm.claim_task(bigint,bigint,integer)') IS NULL
 THEN RAISE EXCEPTION 'Expected explicitly selected P2 database'; END IF;
END $$;

-- A plan targets a sealed capability. New releases get a fresh opt-in roster.
CREATE TABLE rollout_plans (
 capability_id bigint PRIMARY KEY REFERENCES capabilities,
 population integer NOT NULL CHECK(population>=100),
 stage smallint NOT NULL DEFAULT 0 CHECK(stage IN (0,1,5,20,100)),
 revision bigint NOT NULL DEFAULT 0 CHECK(revision>=0),
 changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL CHECK(isfinite(expires_at)),
 CHECK(expires_at>changed_at OR stage=0)
);
CREATE TABLE rollout_members (
 capability_id bigint NOT NULL REFERENCES rollout_plans,
 user_id bigint NOT NULL REFERENCES users,
 position integer NOT NULL CHECK(position>0),
 PRIMARY KEY(capability_id,user_id),
 UNIQUE(capability_id,position)
);
CREATE TRIGGER roster_fixed BEFORE UPDATE OR DELETE ON rollout_members
 FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE TABLE rollout_changes (
 capability_id bigint NOT NULL REFERENCES rollout_plans,
 revision bigint NOT NULL,
 old_stage smallint NOT NULL,
 new_stage smallint NOT NULL,
 actor_id bigint NOT NULL REFERENCES users,
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 evidence text NOT NULL CHECK(evidence ~ '^[A-Za-z0-9_.-]{1,96}$'),
 PRIMARY KEY(capability_id,revision),
 UNIQUE(capability_id,evidence)
);
CREATE TRIGGER rollout_history_fixed BEFORE UPDATE OR DELETE ON rollout_changes
 FOR EACH ROW EXECUTE FUNCTION immutable_row();

CREATE FUNCTION plan_rollout(cap bigint, roster bigint[], until_at timestamptz, actor bigint) RETURNS void
 LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE n integer:=cardinality(roster); nonce uuid:=gen_random_uuid(); added integer;
BEGIN
 IF n IS NULL OR n<100 OR until_at<=clock_timestamp()
    OR NOT EXISTS(SELECT FROM users WHERE id=actor AND role='admin' AND status=1)
    OR NOT EXISTS(SELECT FROM capabilities c JOIN open_model_publications p ON p.id=c.publication_id
       WHERE c.id=cap AND c.sealed AND c.enabled AND c.version=p.active_version AND p.enabled)
 THEN RAISE EXCEPTION 'Invalid rollout plan'; END IF;
 INSERT INTO rollout_plans(capability_id,population,expires_at) VALUES(cap,n,until_at);
 INSERT INTO rollout_members
 SELECT cap,u.id,row_number() OVER (ORDER BY sha256(convert_to(nonce::text||'/'||u.id::text,'UTF8')),u.id)
 FROM users u WHERE u.id=ANY(roster) AND u.status=1 AND u.role='user';
 GET DIAGNOSTICS added=ROW_COUNT;
 IF n<>added THEN RAISE EXCEPTION 'Roster must contain distinct eligible users'; END IF;
 INSERT INTO rollout_changes VALUES(cap,0,0,0,actor,DEFAULT,'enrolled');
END $$;

-- evidence identifies a reviewed report. External test thresholds are checked by the operator.
CREATE FUNCTION change_rollout(cap bigint, expected bigint, target integer, actor bigint, report text)
 RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE p rollout_plans;
BEGIN
 IF NOT EXISTS(SELECT FROM users WHERE id=actor AND role='admin' AND status=1)
 THEN RAISE EXCEPTION 'Administrator required'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('hs_mm.rollout/'||cap,0));
 SELECT * INTO STRICT p FROM rollout_plans WHERE capability_id=cap FOR UPDATE;
 IF p.revision IS DISTINCT FROM expected OR target IS NULL OR target=p.stage OR
   (target>p.stage AND target<>CASE p.stage WHEN 0 THEN 1 WHEN 1 THEN 5 WHEN 5 THEN 20 ELSE 100 END)
 THEN RAISE EXCEPTION 'Stale or skipped rollout step'; END IF;
 IF target>p.stage AND (p.expires_at<=clock_timestamp() OR
    NOT EXISTS(SELECT FROM capabilities c JOIN open_model_publications m ON m.id=c.publication_id
      WHERE c.id=cap AND c.enabled AND c.sealed AND m.active_version=c.version AND m.enabled)
    OR pick_route(cap) IS NULL
    OR EXISTS(SELECT FROM requests q JOIN reservations r ON r.request_id=q.id
             LEFT JOIN task_control t ON t.task_id=r.task_id
             WHERE q.capability_id=cap AND r.state='held' AND
              (t.step IS NULL OR t.step IN ('review','reconcile','done') OR t.deadline_at<=clock_timestamp())))
 THEN RAISE EXCEPTION 'Resolve outstanding risk before promotion'; END IF;
 INSERT INTO rollout_changes VALUES(cap,p.revision+1,p.stage,target,actor,DEFAULT,report);
 UPDATE rollout_plans SET revision=revision+1,stage=target,changed_at=clock_timestamp()
 WHERE capability_id=cap;
 RETURN p.revision+1;
END $$;

-- Call in the same READ COMMITTED transaction as admission. A shared lock ends at commit.
-- Returns a routing decision, never authorization. Both writers retain normal auth and idempotency.
CREATE FUNCTION rollout_writer(cap bigint, uid bigint, app uuid, kid uuid, digest text) RETURNS text
 LANGUAGE plpgsql SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
DECLARE p rollout_plans; prior record;
BEGIN
 IF current_setting('transaction_isolation')<>'read committed' OR digest IS NULL OR digest !~ '^[a-f0-9]{64}$'
    OR NOT EXISTS(SELECT FROM open_applications a JOIN open_api_keys k ON k.application_id=a.id
       JOIN users u ON u.id=a.owner_id WHERE a.id=app AND u.id=uid AND k.id=kid AND k.active AND u.status=1)
 THEN RAISE EXCEPTION 'Invalid routing identity'; END IF;
 PERFORM pg_advisory_xact_lock_shared(hashtextextended('hs_mm.rollout/'||cap,0));
 SELECT * INTO p FROM rollout_plans WHERE capability_id=cap;
 SELECT g.key_id,g.snapshot ? 'hs_mm' AS tagged,q.capability_id,c.profile INTO prior
 FROM open_generations g LEFT JOIN requests q ON q.id=g.id
 LEFT JOIN capabilities c ON c.id=q.capability_id
 WHERE g.application_id=app AND g.idempotency_digest=digest;
 IF FOUND THEN
    IF prior.key_id IS DISTINCT FROM kid OR prior.tagged IS DISTINCT FROM
       (prior.capability_id IS NOT NULL AND prior.profile IS DISTINCT FROM 'native_tx_v1')
       OR (prior.tagged AND prior.capability_id IS DISTINCT FROM cap)
    THEN RAISE EXCEPTION 'Reconcile generation ownership'; END IF;
    RETURN CASE WHEN prior.tagged THEN 'replay_mm' ELSE 'replay_legacy' END;
 END IF;
 IF p.stage>0 AND p.expires_at>clock_timestamp() AND EXISTS(
    SELECT FROM rollout_members m JOIN capabilities c ON c.id=m.capability_id
    JOIN users u ON u.id=m.user_id AND u.status=1 AND u.role='user'
    JOIN open_model_publications o ON o.id=c.publication_id
    WHERE m.capability_id=cap AND m.user_id=uid AND c.enabled AND c.sealed
      AND o.enabled AND o.active_version=c.version AND m.position<=p.population::bigint*p.stage/100)
 THEN RETURN 'mm'; END IF;
 RETURN 'legacy';
END $$;
REVOKE ALL ON rollout_plans,rollout_members,rollout_changes FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION plan_rollout(bigint,bigint[],timestamptz,bigint),
 change_rollout(bigint,bigint,integer,bigint,text),rollout_writer(bigint,bigint,uuid,uuid,text) FROM PUBLIC;
COMMIT;
