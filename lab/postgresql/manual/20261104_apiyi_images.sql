-- Run after filling APIYI_API_KEY with the application token and restarting AIEND.
-- Switch existing catalog rows; IDs, names, model/module tariffs and ACLs are preserved.
-- No server/database changes are performed by merely adding this file.
BEGIN;
CREATE TEMP TABLE apiyi_image_codes(code text PRIMARY KEY) ON COMMIT DROP;
INSERT INTO apiyi_image_codes VALUES
  ('gpt-image-2-text-to-image'),
  ('gpt-image-2-image-edit'),
  ('gpt-image-2-5-text-to-image'),
  ('gpt-image-2-5-image-edit'),
  ('nano-banana-2-text-to-image'),
  ('nano-banana-2-image-edit'),
  ('nano-banana-pro-text-to-image'),
  ('nano-banana-pro-image-edit'),
  ('nano-banana-2-1-text-to-image'),
  ('nano-banana-2-1-image-edit');
DO $$ BEGIN
 IF (SELECT count(*) FROM hidata_ai.ai_models m JOIN apiyi_image_codes c USING(code)) <> 10 THEN
  RAISE EXCEPTION 'Expected all 10 existing image models; initialize the model catalog first';
 END IF;
 IF EXISTS (SELECT 1 FROM hidata_ai.ai_models m JOIN apiyi_image_codes c USING(code)
            JOIN hidata_ai.ai_providers p ON p.id=m.provider_id WHERE p.code NOT IN ('wavespeed','apiyi')) THEN
  RAISE EXCEPTION 'Unexpected source provider; inspect before switching';
 END IF;
END $$;
INSERT INTO hidata_ai.ai_providers(code,name,provider_type,config,status)
VALUES ('apiyi','API易','api','{}'::jsonb,1)
ON CONFLICT(code) DO UPDATE SET status=1;
UPDATE hidata_ai.ai_models m SET provider_id=p.id
FROM hidata_ai.ai_providers p, apiyi_image_codes c
WHERE p.code='apiyi' AND m.code=c.code;
INSERT INTO hidata_common.system_configs
(config_key,config_value,description,is_public,status,created_at,updated_at)
SELECT 'model_provider_route.' || family,
 '{"enabled_provider_codes":["apiyi"],"primary_provider_code":"apiyi"}'::jsonb,
 'API易 image channel',false,1,NOW(),NOW()
FROM (VALUES ('image2'),('image2.5')) AS families(family)
ON CONFLICT(config_key) DO UPDATE SET config_value=EXCLUDED.config_value,status=1,updated_at=NOW();
COMMIT;
