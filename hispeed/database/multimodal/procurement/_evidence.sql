-- Shared by the read-only comparison and disposable-cluster route exercise.
-- Prerequisite: PG16+, a pinned transaction snapshot and a trusted search_path.
-- No raw payload, credential, endpoint, GT, user identifier or upstream job ID in the report.
WITH pilot AS (
    SELECT g.application_id,g.key_id,t.user_id
      FROM open_generations g JOIN generate_tasks t ON t.id=g.task_id
      JOIN users u ON u.id=t.user_id
      JOIN open_applications a ON a.id=g.application_id AND a.owner_id=t.user_id
      JOIN open_api_keys k ON k.id=g.key_id AND k.application_id=g.application_id
     WHERE t.task_id=:'pilot_gt' AND u.account LIKE 'hsverify\_mm\_%'
       AND u.role='user' AND u.status=2 AND NOT k.active
), expected(public_id,catalog_id,family,operation,version,task_type,source) AS (VALUES
    ('doubao-seedream-5-5','doubao-seedream-5-5','image','generate',6,'text_to_image','settled'),
    ('doubao-tts-2.0','doubao-tts-2.0','audio','tts',6,'text_to_audio','settled'),
    ('doubao-seedance-2-5-260628','dreamkey-seedance-2-5','video','generate',1,'text_to_video','estimated')
), evidence AS (
    SELECT e.*,g.id AS generation_id,c.id AS capability_id,r.id AS route_id,ch.id AS channel_id,
           b.provider_code,b.provider_request_id,b.cost_cny,t.cost_point,t.quoted_point,
           t.pricing_snapshot->'settlement_result' AS paid,
           (t.pricing_snapshot#>>'{quote_result,provider_cost_cny}')::numeric AS reserved_cny,
           (t.pricing_snapshot#>>'{policy,point_value_cny}')::numeric AS point_value,
           sale.multiplier,
           (p.enabled AND p.model_id=t.model_id AND p.task_type=e.task_type AND p.active_version=e.version
            AND m.status=1 AND m.model_type=e.family AND s.status=1
            AND c.enabled AND c.sealed AND c.family=e.family AND c.execution='async'
            AND v.model_id=t.model_id AND v.snapshot->>'model_code'=m.code
            AND v.snapshot->'parameters'=p.parameters AND v.snapshot->'defaults'=p.defaults
            AND v.open_media_connection_id IS NOT DISTINCT FROM p.open_media_connection_id
            AND p.open_image_connection_id IS NULL AND v.open_image_connection_id IS NULL
            AND g.snapshot#>>'{release,public_id}'=g.public_model
            AND g.snapshot#>>'{release,version}'=e.version::text
            AND g.snapshot#>>'{release,model_code}'=m.code
            AND g.snapshot#>>'{release,provider_code}'=s.code
            AND g.snapshot#>>'{release,connection}'=coalesce(v.open_media_connection_id::text,'')
            AND sale.multiplier BETWEEN 0.01 AND 100
            AND sale.multiplier=coalesce((v.snapshot->>'retail_multiplier')::numeric,1.5)
            AND sale.multiplier=(t.pricing_snapshot#>>'{commercial,sale,multiplier}')::numeric
            AND t.pricing_snapshot#>'{commercial,require_cost_receipt}'='true'::jsonb
           ) AS version_ok,
           (t.status='success' AND t.task_type=e.task_type AND t.user_id=a.user_id
            AND b.status=t.status AND b.billable AND NOT b.manual_override AND b.cost_source=e.source
            AND b.provider_request_id=t.provider_task_id AND btrim(t.provider_task_id)<>''
            AND b.provider_code=t.pricing_snapshot#>>'{settlement_result,usage,provider_name}'
            AND NOT EXISTS (SELECT FROM provider_balance_calls other
                WHERE other.provider_code=b.provider_code AND other.provider_request_id=b.provider_request_id
                  AND other.task_id<>b.task_id)
           ) AS ledger_ok,
           CASE WHEN e.family='video' THEN
               s.code='dreamkey' AND b.provider_code='osprey' AND b.model_code=e.public_id
               AND t.result_summary#>>'{provider_metadata,seedance_channel}'=b.provider_code
               AND EXISTS (SELECT FROM hs_mm.model_aliases al
                           WHERE al.alias=e.public_id AND al.enabled AND al.publication_id=p.id)
               AND NOT EXISTS (SELECT FROM open_model_publications dup WHERE dup.public_id=e.public_id)
               AND p.open_media_connection_id IS NULL AND r.id IS NULL
           ELSE
               s.code='open_media_v1' AND b.provider_code=s.code AND b.model_code=m.code
               AND cn.enabled AND cn.task_type=e.task_type AND cn.protocol='token6688_runtime_v1'
               AND r.enabled AND r.provider_id=s.id AND ch.state='enabled' AND pa.enabled
               AND ch.code=c.profile AND ch.revision=e.version AND ch.protocol=cn.protocol
               AND ch.endpoint=cn.base_url AND ch.secret_ref='legacy/open_media_connections/'||cn.id
               AND pa.account_code='shadow/connection/'||cn.id AND pm.upstream_code=cn.upstream_model
               AND pm.revision='connection/'||cn.id
           END AS route_ok
      FROM pilot a JOIN open_generations g USING(application_id,key_id)
      JOIN generate_tasks t ON t.id=g.task_id
      JOIN expected e ON e.public_id=g.public_model
      JOIN open_model_publications p ON p.public_id=e.catalog_id
      JOIN open_model_publication_versions v ON v.publication_id=p.id AND v.version=e.version
      JOIN ai_models m ON m.id=t.model_id JOIN ai_providers s ON s.id=m.provider_id
      JOIN hs_mm.capabilities c ON c.publication_id=p.id AND c.version=e.version
          AND c.profile='verify_single_v1' AND c.operation=e.operation
      JOIN hs_mm.tariffs sale ON sale.id=hs_mm.select_tariff(c.id,t.created_at,NULL,NULL)
      LEFT JOIN provider_balance_calls b ON b.task_id=t.task_id
      LEFT JOIN open_media_connections cn ON cn.id=v.open_media_connection_id
      LEFT JOIN hs_mm.routes r ON r.capability_id=c.id
      LEFT JOIN hs_mm.channels ch ON ch.id=r.channel_id
      LEFT JOIN hs_mm.provider_accounts pa ON pa.id=ch.account_id
      LEFT JOIN hs_mm.provider_models pm ON pm.id=r.provider_model_id
), checked AS (
    SELECT *,
        (paid->>'cost_currency'='CNY' AND paid->>'cost_source'='supplier_receipt'
         AND coalesce(paid->'fallback','false'::jsonb)='false'::jsonb
         AND cost_cny>0 AND cost_cny<'Infinity'::numeric
         AND cost_cny=(paid->>'provider_cost_cny')::numeric
         AND cost_cny=(paid#>>'{usage,usage,provider_cost_cny}')::numeric
         AND (NOT ((paid->'usage') ? 'provider_cost_cny')
              OR cost_cny=(paid#>>'{usage,provider_cost_cny}')::numeric)
         AND reserved_cny>=cost_cny AND reserved_cny<'Infinity'::numeric
         AND point_value>0 AND point_value<'Infinity'::numeric
         AND quoted_point=div(reserved_cny*multiplier,nullif(point_value,0))
               + CASE WHEN mod(reserved_cny*multiplier,nullif(point_value,0))=0 THEN 0 ELSE 1 END
         AND cost_point=div(cost_cny*multiplier,nullif(point_value,0))
               + CASE WHEN mod(cost_cny*multiplier,nullif(point_value,0))=0 THEN 0 ELSE 1 END
        ) AS cost_ok
    FROM evidence
)
SELECT count(*)=3 AND count(DISTINCT family)=3 AND count(DISTINCT generation_id)=3
       AND (SELECT count(*) FROM pilot JOIN open_generations USING(application_id,key_id))=3
       AND bool_and((version_ok AND ledger_ok AND cost_ok AND route_ok) IS TRUE) AS evidence_ok,
       coalesce(jsonb_agg(jsonb_build_object('family',family,'version',version,'capability_id',capability_id,
           'route_id',route_id,'channel_id',channel_id,'cost_source',source,'cost_cny',cost_cny::text,
           'quote_cny',reserved_cny::text,'quoted_points',quoted_point,'charged_points',cost_point,
           'receipt_units',CASE WHEN source='settled' THEN (cost_cny*1000000)::bigint END)
           ORDER BY family),'[]'::jsonb) AS evidence_summary,
       coalesce(jsonb_agg(jsonb_build_object('family',family,'version',version_ok,'routing',route_ok,
           'ledger',ledger_ok,'price',cost_ok) ORDER BY family),'[]'::jsonb) AS evidence_checks
FROM checked
\gset
\if :evidence_ok
    \echo :evidence_summary
\else
    \echo :evidence_checks
    DO $$ BEGIN RAISE EXCEPTION 'Review pilot release, route, billable ledger and frozen receipt'; END $$;
\endif
