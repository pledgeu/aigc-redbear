-- Render with render_key_totals.py. Run as a single transaction while writes are drained.
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE @app@.open_generations, @task@.generate_tasks IN SHARE ROW EXCLUSIVE MODE;
CREATE SCHEMA hispeed_spend;
REVOKE ALL ON SCHEMA hispeed_spend FROM PUBLIC;
CREATE TABLE hispeed_spend.by_key (
    application_id uuid NOT NULL,
    key_id uuid NOT NULL,
    spent numeric NOT NULL CHECK (spent >= 0),
    reserved numeric NOT NULL CHECK (reserved >= 0),
    invalid bigint NOT NULL CHECK (invalid >= 0),
    PRIMARY KEY(application_id, key_id)
);

-- Use the exact frozen point value including arbitrary decimal scale. Bad
-- historical amounts must block admission without preventing their correction.
CREATE FUNCTION hispeed_spend.amount(state text, cost bigint, quote bigint, unit_text text)
RETURNS TABLE(spent numeric, reserved numeric, invalid bigint)
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE
    unit numeric;
    hold numeric := CASE WHEN state IN ('pending','processing') THEN greatest(quote::numeric - cost, 0) ELSE 0 END;
BEGIN
    spent := 0; reserved := 0; invalid := 1;
    IF cost IS NULL OR quote IS NULL OR cost < 0 OR quote < 0 THEN
        RETURN NEXT; RETURN;
    END IF;
    IF cost > 0 OR hold > 0 THEN
        IF unit_text IS NULL OR NOT pg_input_is_valid(unit_text, 'numeric') THEN
            RETURN NEXT; RETURN;
        END IF;
        unit := unit_text::numeric;
        IF unit <= 0 OR unit >= 'Infinity'::numeric THEN RETURN NEXT; RETURN; END IF;
        spent := cost * unit;
        reserved := hold * unit;
    END IF;
    invalid := 0;
    RETURN NEXT;
END;
$$;

CREATE VIEW hispeed_spend.source_totals AS
    SELECT g.application_id, g.key_id, sum(v.spent) AS spent, sum(v.reserved) AS reserved, sum(v.invalid)::bigint AS invalid
    FROM @app@.open_generations g
    JOIN @task@.generate_tasks t ON t.id = g.task_id
    CROSS JOIN LATERAL hispeed_spend.amount(t.status, t.cost_point, t.quoted_point,
        t.pricing_snapshot #>> '{policy,point_value_cny}') v
    WHERE g.key_id IS NOT NULL GROUP BY g.application_id, g.key_id;
INSERT INTO hispeed_spend.by_key SELECT * FROM hispeed_spend.source_totals;

-- Each change uses the same PG transaction as its source. Keep the key
-- identity, not the budget ID. A key rotation simply changes the read join.
CREATE FUNCTION hispeed_spend.adjust(app uuid, k uuid, s numeric, r numeric, bad bigint,
                                     first_task bigint DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    UPDATE hispeed_spend.by_key SET spent=spent+s, reserved=reserved+r, invalid=invalid+bad
    WHERE application_id=app AND key_id=k;
    IF NOT FOUND THEN
        -- Only a genuinely first link can initialize a key. Never recreate
        -- missing history from the next settlement, refund or new hold.
        IF first_task IS NULL OR EXISTS (
            SELECT 1 FROM @app@.open_generations
            WHERE application_id=app AND key_id=k AND task_id IS NOT NULL AND task_id<>first_task
        ) THEN
            RAISE EXCEPTION 'Missing API key totals, reconcile before continuing';
        END IF;
        INSERT INTO hispeed_spend.by_key AS b VALUES (app, k, s, r, bad)
        ON CONFLICT (application_id,key_id) DO UPDATE
        SET spent=b.spent+s, reserved=b.reserved+r, invalid=b.invalid+bad;
    END IF;
END;
$$;

CREATE FUNCTION hispeed_spend.on_link() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE v record;
BEGIN
    IF TG_OP='TRUNCATE' THEN DELETE FROM hispeed_spend.by_key; RETURN NULL; END IF;
    IF TG_OP='UPDATE' AND (OLD.application_id, OLD.key_id, OLD.task_id)
        IS NOT DISTINCT FROM (NEW.application_id, NEW.key_id, NEW.task_id) THEN RETURN NULL; END IF;
    -- Serialize changes of link ownership with task settlement. Locking the
    -- task first also makes a concurrent settlement visible after waiting.
    IF TG_OP <> 'INSERT' AND OLD.key_id IS NOT NULL AND OLD.task_id IS NOT NULL THEN
        SELECT a.* INTO STRICT v FROM @task@.generate_tasks t
        CROSS JOIN LATERAL hispeed_spend.amount(t.status,t.cost_point,t.quoted_point,
            t.pricing_snapshot #>> '{policy,point_value_cny}') a WHERE t.id=OLD.task_id FOR UPDATE OF t;
        PERFORM hispeed_spend.adjust(OLD.application_id, OLD.key_id, -v.spent, -v.reserved, -v.invalid);
    END IF;
    IF TG_OP <> 'DELETE' AND NEW.key_id IS NOT NULL AND NEW.task_id IS NOT NULL THEN
        SELECT a.* INTO STRICT v FROM @task@.generate_tasks t
        CROSS JOIN LATERAL hispeed_spend.amount(t.status,t.cost_point,t.quoted_point,
            t.pricing_snapshot #>> '{policy,point_value_cny}') a WHERE t.id=NEW.task_id FOR UPDATE OF t;
        PERFORM hispeed_spend.adjust(NEW.application_id, NEW.key_id, v.spent, v.reserved, v.invalid, NEW.task_id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION hispeed_spend.on_task() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    link record;
    prev record;
    curr record;
BEGIN
    IF (OLD.status IN ('pending','processing')) = (NEW.status IN ('pending','processing'))
       AND OLD.cost_point=NEW.cost_point AND OLD.quoted_point=NEW.quoted_point
       AND (OLD.pricing_snapshot #>> '{policy,point_value_cny}') IS NOT DISTINCT FROM
           (NEW.pricing_snapshot #>> '{policy,point_value_cny}') THEN RETURN NULL; END IF;
    SELECT application_id, key_id INTO link FROM @app@.open_generations
        WHERE task_id=NEW.id AND key_id IS NOT NULL;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT * INTO prev FROM hispeed_spend.amount(OLD.status, OLD.cost_point, OLD.quoted_point,
        OLD.pricing_snapshot #>> '{policy,point_value_cny}');
    SELECT * INTO curr FROM hispeed_spend.amount(NEW.status, NEW.cost_point, NEW.quoted_point,
        NEW.pricing_snapshot #>> '{policy,point_value_cny}');
    IF (prev.spent,prev.reserved,prev.invalid) IS NOT DISTINCT FROM
       (curr.spent,curr.reserved,curr.invalid) THEN RETURN NULL; END IF;
    -- Refund marks the task failed before locking the wallet. Match the order
    -- used by admission and successful settlement even in that path.
    PERFORM 1 FROM @app@.user_point_accounts WHERE user_id=NEW.user_id FOR UPDATE;
    PERFORM hispeed_spend.adjust(link.application_id, link.key_id, curr.spent-prev.spent,
        curr.reserved-prev.reserved, curr.invalid-prev.invalid);
    RETURN NULL;
END;
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA hispeed_spend FROM PUBLIC;
CREATE TRIGGER hs_budget_link AFTER INSERT OR DELETE OR UPDATE OF application_id,key_id,task_id
    ON @app@.open_generations FOR EACH ROW EXECUTE FUNCTION hispeed_spend.on_link();
CREATE TRIGGER hs_budget_reset AFTER TRUNCATE ON @app@.open_generations
    FOR EACH STATEMENT EXECUTE FUNCTION hispeed_spend.on_link();
CREATE TRIGGER hs_budget_task AFTER UPDATE OF status,cost_point,quoted_point,pricing_snapshot
    ON @task@.generate_tasks FOR EACH ROW EXECUTE FUNCTION hispeed_spend.on_task();
COMMIT;
