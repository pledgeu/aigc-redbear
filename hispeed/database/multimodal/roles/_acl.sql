-- One static permission list for install and rollback. No blanket or future object grants.
:verb USAGE ON SCHEMA hidata_common :recipient hs_legacy_runtime, hs_mm_observer, hs_mm_pilot;
:verb USAGE ON SCHEMA hs_mm, hs_mm_access :recipient hs_mm_observer, hs_mm_pilot;
:verb USAGE ON SCHEMA hs_mm_observe :recipient hs_mm_observer;
:verb SELECT ON hs_mm_access.open_api_keys, hs_mm_access.ai_providers, hs_mm_access.system_configs
    :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT ON hs_mm_access.open_webhook_configs :recipient hs_mm_pilot;
:verb SELECT ON hs_mm_observe.users, hs_mm_observe.open_generations, hs_mm_observe.generate_tasks :recipient hs_mm_observer;

-- Independent service profiles. No role inherits another. Caller identity arrives pre-authenticated.
:verb SELECT (id,status) ON hidata_common.users :recipient hs_mm_observer;
:verb SELECT (id,status,account,role) ON hidata_common.users :recipient hs_mm_pilot;
:verb SELECT (id,application_id,budget_id,active) ON hidata_common.open_api_keys :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT (id,code,name,provider_type,status,created_at,updated_at) ON hidata_common.ai_providers
    :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT (id,protocol,enabled,upstream_model) ON hidata_common.open_image_connections :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT (id,protocol,enabled,task_type,upstream_model,lane_id) ON hidata_common.open_media_connections
    :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT ON hidata_common.open_api_key_budgets,hidata_common.ai_models,hidata_common.open_model_publication_versions
    :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT (id,owner_id) ON hidata_common.open_applications :recipient hs_mm_observer;
:verb SELECT (id,public_id,model_id,task_type,open_image_connection_id,open_media_connection_id,display_name,
              description,defaults,parameters,input_schema,active_version,enabled,created_at,updated_at)
    ON hidata_common.open_model_publications :recipient hs_mm_observer;
:verb SELECT (id,task_id,public_model) ON hidata_common.open_generations :recipient hs_mm_observer;
:verb SELECT (id,cost_point,quoted_point,pricing_snapshot,status) ON hidata_common.generate_tasks :recipient hs_mm_observer;
:verb SELECT (task_id,provider_code,model_code,provider_request_id,status,billable,cost_cny,cost_source,manual_override)
    ON hidata_common.provider_balance_calls :recipient hs_mm_observer;
:verb SELECT (generation_id,sale_tariff_id) ON hs_mm.requests :recipient hs_mm_observer;
:verb SELECT (id,provider_id,account_id,code,revision,protocol,state) ON hs_mm.channels :recipient hs_mm_observer, hs_mm_pilot;
:verb SELECT (base_url) ON hidata_common.open_media_connections :recipient hs_mm_observer;
:verb SELECT (secret_ref,endpoint) ON hs_mm.channels :recipient hs_mm_observer;
:verb SELECT ON hs_mm.key_validity, hs_mm.key_policies, hs_mm.key_networks, hs_mm.key_models,
    hs_mm.model_aliases, hs_mm.capabilities, hs_mm.ports, hs_mm.provider_accounts, hs_mm.provider_models,
    hs_mm.routes, hs_mm.channel_health, hs_mm.meters, hs_mm.tariffs, hs_mm.rates
    :recipient hs_mm_observer, hs_mm_pilot;
:verb EXECUTE ON FUNCTION hs_mm.key_permits(uuid,uuid,bigint,inet,boolean),
    hs_mm.select_tariff(bigint,timestamptz,bigint,bigint) :recipient hs_mm_observer, hs_mm_pilot;

-- For SELECT ... FOR SHARE/UPDATE PostgreSQL also needs UPDATE on at least one column.
-- These grants do permit timestamp updates, not edits to routing, limits, status or identities.
:verb UPDATE (updated_at) ON hidata_common.users, hidata_common.ai_models,hidata_common.ai_providers,
    hidata_common.open_model_publications, hs_mm.key_policies :recipient hs_mm_pilot;
:verb UPDATE (created_at) ON hidata_common.open_applications,hidata_common.open_api_key_budgets,
    hidata_common.open_image_connections,hidata_common.open_media_connections,
    hidata_common.open_application_files,hidata_common.generate_task_outputs,
    hidata_common.open_webhook_deliveries, hs_mm.file_policies,hs_mm.requests :recipient hs_mm_pilot;
:verb UPDATE (last_used_at) ON hidata_common.open_api_keys :recipient hs_mm_pilot;
:verb UPDATE (sealed) ON hs_mm.capabilities :recipient hs_mm_pilot;
:verb SELECT ON hidata_common.open_applications,hidata_common.open_model_publications,
    hidata_common.orders,hidata_common.open_application_files :recipient hs_mm_pilot;
:verb SELECT (plan_id,user_id,status,started_at,expired_at,id) ON hidata_common.user_subscriptions :recipient hs_mm_pilot;
:verb SELECT (id,application_id,enabled) ON hidata_common.open_webhook_configs :recipient hs_mm_pilot;
:verb SELECT (id,generation_id,config_id,status,event_type,attempts,lease_token,lease_until), INSERT
    ON hidata_common.open_webhook_deliveries :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (task_id,snapshot,public_model) ON hidata_common.open_generations :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (status,started_at,updated_at,provider_task_id,pricing_snapshot,finished_at,
    progress,cost_point,error_code) ON hidata_common.generate_tasks :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (status) ON hidata_common.files :recipient hs_mm_pilot;
:verb SELECT, INSERT ON hidata_common.generate_task_outputs :recipient hs_mm_pilot;

-- Existing invoker wallet and membership sync. Trusted service only, never grant to an API customer.
:verb SELECT, UPDATE (balance,frozen_balance,updated_at) ON hidata_common.user_point_accounts :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (metadata) ON hidata_common.point_transactions :recipient hs_mm_pilot;
:verb SELECT, INSERT ON hs_mm.requests, hs_mm.reservation_events, hs_mm.io_items, hs_mm.image_usage,
    hs_mm.audio_usage, hs_mm.video_usage, hs_mm.bill_lines, hs_mm.cost_receipts,
    hs_mm.file_policies, hs_mm.request_files :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (state,calculated_points,charged_points,updated_at) ON hs_mm.reservations :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (state,upstream_id,http_status,error_code,finished_at) ON hs_mm.attempts :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (step,next_run_at,retry_count,lease_token,lease_until,last_error) ON hs_mm.task_control :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (attempt_id,state,processed_at) ON hs_mm.callback_inbox :recipient hs_mm_pilot;
:verb SELECT, INSERT, UPDATE (finished_at,http_status,error_code) ON hs_mm.delivery_attempts :recipient hs_mm_pilot;
:verb UPDATE (state) ON hs_mm.file_policies :recipient hs_mm_pilot;
:verb SELECT (event,object_id) ON hs_mm.audit_events :recipient hs_mm_pilot;
:verb INSERT ON hs_mm.http_logs, hs_mm.audit_events :recipient hs_mm_pilot;
:verb SELECT ON hs_mm.line_amounts, hs_mm.request_report :recipient hs_mm_pilot;
:verb EXECUTE ON FUNCTION hs_mm.pick_route(bigint,bigint[]), hs_mm.lock_task(uuid),
    hs_mm.check_key_hold(uuid,uuid), hs_mm.wallet_lots(bigint,bigint,bigint,hs_mm.reservation_events,bigint),
    hs_mm.apply_wallet(uuid,text,bigint,text), hs_mm.validate_usage(hs_mm.requests), hs_mm.capture_request(uuid),
    hs_mm.check_media_owner(bigint,uuid,uuid), hs_mm.claim_task(bigint,bigint,integer),
    hs_mm.finish_task_step(bigint,uuid,text,integer,text) :recipient hs_mm_pilot;

-- Original standalone API and worker runtime. No admin configuration, migrations, or table ownership.
:verb SELECT ON public.hispeed_schema_version,hidata_common.admin_permissions,hidata_common.plans,
    hidata_common.system_configs,hidata_common.open_model_publication_versions :recipient hs_legacy_runtime;
:verb SELECT, UPDATE (updated_at) ON hidata_common.ai_models,hidata_common.ai_providers,
    hidata_common.open_model_publications :recipient hs_legacy_runtime;
:verb SELECT, UPDATE (created_at) ON hidata_common.open_image_connections,hidata_common.open_media_connections :recipient hs_legacy_runtime;
:verb SELECT, INSERT, UPDATE ON hidata_common.users,hidata_common.user_profiles,hidata_common.phone_identities,
    hidata_common.auth_sessions,hidata_common.login_guards,hidata_common.open_applications,
    hidata_common.open_api_keys,hidata_common.open_api_key_budgets,hidata_common.open_generations,
    hidata_common.open_webhook_configs,hidata_common.open_webhook_deliveries,hidata_common.generate_tasks,
    hidata_common.files,hidata_common.user_subscriptions,hidata_common.orders,hidata_common.payments,
    hidata_common.provider_balance_accounts,hidata_common.provider_balance_calls :recipient hs_legacy_runtime;
:verb SELECT, INSERT ON hidata_common.operation_logs,hidata_common.open_application_files,
    hidata_common.generate_task_outputs,hidata_common.provider_balance_transactions :recipient hs_legacy_runtime;
:verb SELECT, INSERT, UPDATE (balance,frozen_balance,updated_at) ON hidata_common.user_point_accounts :recipient hs_legacy_runtime;
:verb SELECT, INSERT, UPDATE (metadata) ON hidata_common.point_transactions :recipient hs_legacy_runtime;
:verb DELETE ON hidata_common.login_guards,hidata_common.auth_sessions :recipient hs_legacy_runtime;
-- The legacy worker deletes stale output rows before writing results and creating assets.
-- Only the 33-table synthetic SQL fixture lacks the Django asset table.
:verb DELETE ON hidata_common.generate_task_outputs :recipient hs_legacy_runtime;
SELECT to_regclass('hidata_common.user_assets') IS NOT NULL AS has_assets \gset
\if :has_assets
    :verb SELECT, INSERT ON hidata_common.user_assets :recipient hs_legacy_runtime;
\endif
