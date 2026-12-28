DO $$
BEGIN
    IF (SELECT count(*) FROM pg_trigger WHERE tgrelid IN ('hs_mm.requests'::regclass,'hs_mm.attempts'::regclass)
           AND tgname='canary_gate' AND tgenabled='O' AND tgfoid='hs_mm.canary_admission()'::regprocedure)<>2
       OR (SELECT count(*) FROM pg_index WHERE indexrelid IN
            ('hs_mm.canary_request_once'::regclass,'hs_mm.canary_attempt_once'::regclass)
            AND indisvalid AND indisready AND indisunique)<>2
       OR (SELECT count(*) FROM canary_slots x JOIN capabilities c ON c.id=x.capability_id
           JOIN tariffs sale ON sale.id=x.sale_tariff_id AND sale.capability_id=c.id
           JOIN tariffs cost ON cost.id=x.cost_tariff_id AND cost.route_id=x.route_id
           JOIN rates price ON price.tariff_id=cost.id
           JOIN routes r ON r.id=x.route_id AND r.capability_id=c.id
           JOIN channels h ON h.id=x.channel_id AND h.id=r.channel_id
           WHERE c.version=6 AND c.sealed AND c.execution='async'
             AND c.profile=CASE x.slot WHEN 'fault' THEN 'internal_fault_v1' ELSE 'internal_live_v1' END
             AND c.family=CASE x.slot WHEN 'image' THEN 'image' ELSE 'audio' END
             AND sale.multiplier=1.5 AND sale.currency='CNY' AND sale.side='sale' AND sale.sealed
             AND cost.currency='CNY' AND cost.side='cost' AND cost.sealed AND price.required
             AND price.meter='supplier.units' AND price.variant='base' AND price.step=1
             AND price.unit_price=0.000001 AND c.enabled=x.enabled AND r.enabled=x.enabled
             AND h.state=CASE WHEN x.enabled THEN 'enabled' ELSE 'disabled' END
             AND (CASE WHEN x.enabled THEN pick_route(c.id)=r.id ELSE pick_route(c.id) IS NULL END))<>3
       OR EXISTS (SELECT FROM canary_slots x JOIN attempts a USING(capability_id)
                  WHERE x.slot='fault' OR a.channel_id<>x.channel_id OR a.route_id<>x.route_id
                     OR a.cost_tariff_id<>x.cost_tariff_id OR a.attempt_no<>1)
       OR EXISTS (SELECT FROM canary_slots x JOIN requests q USING(capability_id)
                  WHERE q.user_id<>x.user_id OR q.application_id<>x.application_id
                    OR q.key_id IS DISTINCT FROM x.key_id OR q.sale_tariff_id<>x.sale_tariff_id
                    OR q.max_points IS NULL OR q.max_points NOT BETWEEN 1 AND x.limit_points)
    THEN RAISE EXCEPTION 'Invalid pricing, execution boundary, or captured scope'; END IF;
END $$;
