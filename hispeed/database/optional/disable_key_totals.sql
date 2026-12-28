-- Revert all readers to original queries before removing maintenance.
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE @app@.open_generations, @task@.generate_tasks IN SHARE ROW EXCLUSIVE MODE;
DROP TRIGGER hs_budget_link ON @app@.open_generations;
DROP TRIGGER hs_budget_reset ON @app@.open_generations;
DROP TRIGGER hs_budget_task ON @task@.generate_tasks;
ALTER SCHEMA hispeed_spend RENAME TO hispeed_spend_retired;
COMMIT;
