-- Preserve ORM column shape without granting wholesale config, digest or callback secrets.
CREATE SCHEMA hs_mm_access;
CREATE SCHEMA hs_mm_observe;
COMMENT ON SCHEMA hs_mm_access IS 'hispeed/access/v1/orm';
COMMENT ON SCHEMA hs_mm_observe IS 'hispeed/access/v1/observe';
REVOKE ALL ON SCHEMA hs_mm_access, hs_mm_observe FROM PUBLIC;

CREATE VIEW hs_mm_access.system_configs WITH (security_barrier=true) AS
SELECT id,config_key,config_value,NULL::text AS description,is_public,status,created_at,updated_at
FROM hidata_common.system_configs
WHERE config_key IN ('hispeed.inference.quotas.v1','hispeed.operations.v1','generation_pricing_policy')
   OR starts_with(config_key, 'hispeed.scope.v1.') OR starts_with(config_key, 'model_access:')
   OR starts_with(config_key, 'hispeed.hidden.') OR starts_with(config_key, 'hispeed.tier.user.')
   OR starts_with(config_key, 'hispeed.limits.user.');
CREATE VIEW hs_mm_access.open_api_keys WITH (security_barrier=true) AS
SELECT id,application_id,''::varchar(100) AS name,''::varchar(24) AS prefix,
       NULL::varchar(64) AS digest,active,created_at,last_used_at,budget_id
FROM hidata_common.open_api_keys;
CREATE VIEW hs_mm_access.ai_providers WITH (security_barrier=true) AS
SELECT id,code,name,provider_type,'{}'::jsonb AS config,status,created_at,updated_at
FROM hidata_common.ai_providers;
CREATE VIEW hs_mm_access.open_webhook_configs WITH (security_barrier=true) AS
SELECT id,application_id,version,NULL::varchar(2048) AS url,enabled,NULL::text AS encrypted_key,updated_at
FROM hidata_common.open_webhook_configs;

-- Independent projection for supplier reconciliation. No prompts, output URLs or callback credentials.
CREATE VIEW hs_mm_observe.users WITH (security_barrier=true) AS
SELECT id,status,role,CASE WHEN starts_with(account,'hsverify_mm_') THEN 'hsverify_mm_' END AS account
FROM hidata_common.users;
CREATE VIEW hs_mm_observe.open_generations WITH (security_barrier=true) AS
SELECT id,application_id,key_id,public_model,task_id,
       jsonb_build_object('release', jsonb_build_object(
           'public_id',snapshot#>'{release,public_id}', 'version',snapshot#>'{release,version}',
           'provider_code',snapshot#>'{release,provider_code}', 'model_code',snapshot#>'{release,model_code}',
           'connection',snapshot#>'{release,connection}')) AS snapshot
FROM hidata_common.open_generations;
CREATE VIEW hs_mm_observe.generate_tasks WITH (security_barrier=true) AS
SELECT id,task_id,user_id,model_id,task_type,status,created_at,quoted_point,cost_point,provider_task_id,
       jsonb_build_object('provider_metadata',jsonb_build_object(
           'seedance_channel',result_summary#>'{provider_metadata,seedance_channel}')) AS result_summary,
       jsonb_strip_nulls(jsonb_build_object(
           'policy',jsonb_build_object('point_value_cny',pricing_snapshot#>'{policy,point_value_cny}'),
           'commercial',jsonb_build_object(
               'sale',jsonb_build_object('multiplier',pricing_snapshot#>'{commercial,sale,multiplier}'),
               'require_cost_receipt',pricing_snapshot#>'{commercial,require_cost_receipt}'),
           'quote_result',jsonb_build_object('provider_cost_cny',pricing_snapshot#>'{quote_result,provider_cost_cny}'),
           'settlement_result',jsonb_build_object(
               'provider_cost_cny',s->'provider_cost_cny','cost_currency',s->'cost_currency',
               'cost_source',s->'cost_source','fallback',s->'fallback',
               'usage',jsonb_build_object(
                   'provider_name',s#>'{usage,provider_name}',
                   'provider_cost_cny',s#>'{usage,provider_cost_cny}',
                   'usage',jsonb_build_object('provider_cost_cny',s#>'{usage,usage,provider_cost_cny}')))
       )) AS pricing_snapshot
FROM hidata_common.generate_tasks CROSS JOIN LATERAL (SELECT pricing_snapshot->'settlement_result' AS s) AS money;
REVOKE ALL ON ALL TABLES IN SCHEMA hs_mm_access, hs_mm_observe FROM PUBLIC;
