-- One explicit list for GRANT and REVOKE. No ownership or default privileges.
:verb USAGE ON SCHEMA hidata_common :recipient hs_login_api, hs_login_worker, hs_login_maintenance, hs_login_webhook, hs_login_admin;
:verb SELECT ON public.hispeed_schema_version :recipient hs_login_api, hs_login_admin;
:verb SELECT ON hidata_common.ai_models,hidata_common.generate_tasks,hidata_common.open_generations,
     hidata_common.generate_task_outputs,hidata_common.open_applications
     :recipient hs_login_api,hs_login_worker,hs_login_maintenance,hs_login_webhook,hs_login_admin;

-- Existing backend and management entrypoints. Both authenticate and reconcile orders.
:verb SELECT,INSERT,UPDATE ON hidata_common.users,hidata_common.user_profiles,hidata_common.phone_identities,
     hidata_common.personal_invitations,hidata_common.referral_coupons,hidata_common.orders,
     hidata_common.user_subscriptions,hidata_common.payments :recipient hs_login_api,hs_login_admin;
:verb SELECT,INSERT,UPDATE,DELETE ON hidata_common.auth_sessions,hidata_common.login_guards
     :recipient hs_login_api,hs_login_admin;
:verb SELECT,INSERT ON hidata_common.operation_logs :recipient hs_login_api,hs_login_admin;
:verb SELECT ON hidata_common.admin_permissions, hidata_common.open_api_keys,hidata_common.open_api_key_budgets,
     hidata_common.open_webhook_configs,hidata_common.open_webhook_deliveries,hidata_common.open_application_files,
     hidata_common.user_assets :recipient hs_login_api,hs_login_admin;
:verb INSERT,UPDATE(created_at) ON hidata_common.open_applications :recipient hs_login_api,hs_login_admin;
:verb UPDATE(snapshot) ON hidata_common.open_generations :recipient hs_login_api,hs_login_admin,hs_login_maintenance,hs_login_webhook,hs_login_worker;
:verb SELECT ON hidata_common.plans,hidata_common.open_model_publications,hidata_common.open_model_publication_versions,
     hidata_common.open_media_connections,hidata_common.open_image_connections,hidata_common.ai_providers
     :recipient hs_login_api,hs_login_worker,hs_login_admin;
:verb SELECT ON hidata_common.system_configs :recipient hs_login_api,hs_login_worker,hs_login_admin,hs_login_webhook;
:verb SELECT ON hidata_common.ark_portrait_assets,hidata_common.ark_provider_accounts :recipient hs_login_api,hs_login_worker;

-- Party locks on published rows use a single non-policy UPDATE column.
:verb UPDATE(updated_at) ON hidata_common.ai_models,hidata_common.ai_providers,hidata_common.open_model_publications
     :recipient hs_login_api;
:verb UPDATE(created_at) ON hidata_common.open_media_connections,hidata_common.open_image_connections :recipient hs_login_api;
:verb INSERT,UPDATE(name,active,budget_id,last_used_at) ON hidata_common.open_api_keys :recipient hs_login_api;
:verb INSERT,UPDATE(spend_limit_cny) ON hidata_common.open_api_key_budgets :recipient hs_login_api;
:verb INSERT,UPDATE(task_id,public_model) ON hidata_common.open_generations :recipient hs_login_api;
:verb INSERT ON hidata_common.open_webhook_configs,hidata_common.open_application_files,hidata_common.generate_tasks
     :recipient hs_login_api;
:verb INSERT,UPDATE ON hidata_common.open_webhook_deliveries :recipient hs_login_api;

-- Django deletes a temporary file on failed upload and removes unused import records.
:verb SELECT ON hidata_common.files :recipient hs_login_api,hs_login_worker,hs_login_admin;
:verb INSERT,UPDATE(status,metadata),DELETE ON hidata_common.files :recipient hs_login_api,hs_login_worker;
:verb UPDATE(checksum) ON hidata_common.files :recipient hs_login_api;
:verb DELETE ON hidata_common.open_application_files :recipient hs_login_api;
:verb SELECT, INSERT, UPDATE(balance,frozen_balance,updated_at) ON hidata_common.user_point_accounts
     :recipient hs_login_api,hs_login_worker,hs_login_admin;
:verb SELECT, INSERT, UPDATE(metadata) ON hidata_common.point_transactions
     :recipient hs_login_api,hs_login_worker,hs_login_admin,hs_login_maintenance;
:verb UPDATE(status,progress,provider_task_id,result_summary,pricing_snapshot,cost_point,error_code,error_message,
     started_at,finished_at,updated_at) ON hidata_common.generate_tasks
     :recipient hs_login_api,hs_login_worker,hs_login_admin;
:verb UPDATE(dispatch_status,dispatch_attempts,last_dispatch_at,last_celery_task_id,dispatch_error)
     ON hidata_common.generate_tasks :recipient hs_login_api,hs_login_worker,hs_login_maintenance;
:verb UPDATE(input_files) ON hidata_common.generate_tasks :recipient hs_login_api;

-- Only a generation worker may replace outputs. Its task ID and owner must be checked in the same query.
:verb INSERT,DELETE ON hidata_common.generate_task_outputs :recipient hs_login_worker;
:verb SELECT,INSERT ON hidata_common.user_assets :recipient hs_login_worker,hs_login_pilot;
:verb SELECT ON hidata_common.open_application_files,hidata_common.user_profiles,hidata_common.user_subscriptions
     :recipient hs_login_worker;
:verb UPDATE(updated_at) ON hidata_common.users :recipient hs_login_worker;

-- Membership benefit sync can create a missing inviter wallet and record an order commission.
-- reward_user_label() loads a complete User through the current ORM.
:verb SELECT ON hidata_common.users,hidata_common.orders :recipient hs_login_worker,hs_login_maintenance;
:verb UPDATE(metadata,updated_at) ON hidata_common.orders :recipient hs_login_worker,hs_login_maintenance;
:verb SELECT,INSERT,UPDATE(balance,updated_at) ON hidata_common.user_point_accounts :recipient hs_login_maintenance;
:verb SELECT,UPDATE(updated_at) ON hidata_common.ai_providers :recipient hs_login_maintenance;
:verb SELECT,UPDATE(balance,last_synced_at,last_alert_at,last_alert_error,alert_claimed_at,updated_at)
     ON hidata_common.provider_balance_accounts :recipient hs_login_maintenance;
:verb SELECT,INSERT,UPDATE ON hidata_common.provider_balance_calls :recipient hs_login_maintenance,hs_login_admin;
:verb SELECT,INSERT ON hidata_common.provider_balance_transactions :recipient hs_login_maintenance,hs_login_admin;

-- The sweep materializes payloads and reserves leases. Only the delivery process needs the signing material.
:verb SELECT(id,application_id,enabled) ON hidata_common.open_webhook_configs :recipient hs_login_maintenance;
:verb SELECT,UPDATE(status,next_attempt_at,lease_token,lease_until,last_error,event_type,payload,created_at)
     ON hidata_common.open_webhook_deliveries :recipient hs_login_maintenance;
:verb SELECT(id,status) ON hidata_common.users :recipient hs_login_webhook;
:verb SELECT ON hidata_common.open_webhook_configs,hidata_common.open_api_keys,hidata_common.open_api_key_budgets
     :recipient hs_login_webhook;
:verb SELECT(id,file_type,user_id,status) ON hidata_common.files :recipient hs_login_maintenance,hs_login_webhook;
:verb SELECT,UPDATE(status,next_attempt_at,lease_token,lease_until,last_error,attempts,cycle_attempts,delivered_at,http_status)
     ON hidata_common.open_webhook_deliveries :recipient hs_login_webhook;

-- The management API edits policy, provider configuration, plans and catalog revisions.
:verb INSERT,UPDATE ON hidata_common.plans,hidata_common.ai_models,hidata_common.ai_providers,
     hidata_common.open_model_publications,hidata_common.open_image_connections,hidata_common.open_media_connections,
     hidata_common.system_configs :recipient hs_login_admin;
:verb INSERT ON hidata_common.open_model_publication_versions :recipient hs_login_admin;
:verb SELECT,INSERT,UPDATE ON hidata_common.support_tickets,hidata_common.provider_balance_accounts :recipient hs_login_admin;
:verb UPDATE(visibility,status,updated_at) ON hidata_common.user_assets :recipient hs_login_admin;

-- These are route identifiers, not credentials. Never expose encrypted_key or the provider config to the pilot.
:verb SELECT(base_url) ON hidata_common.open_media_connections :recipient hs_login_pilot;
:verb SELECT(secret_ref,endpoint) ON hs_mm.channels :recipient hs_login_pilot;
