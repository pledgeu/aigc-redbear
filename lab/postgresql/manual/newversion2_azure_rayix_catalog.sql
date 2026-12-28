-- 手动SQL，未执行。连接 app 审阅执行。
-- 新服务商及模型默认禁用；不复制来源密钥、价格，不覆盖已有参数/状态。
-- 提前备份；人工核对API配置和真实资费后再从管理后台启用，不自动切换模型家族路由。
BEGIN;
SET LOCAL hidata.apply_newversion2_models = 'false';
DO $$
BEGIN
    IF current_database() <> 'app' THEN
        RAISE EXCEPTION '目标数据库不在允许清单';
    END IF;
    IF current_setting('hidata.apply_newversion2_models', true) IS DISTINCT FROM 'true' THEN
        RAISE EXCEPTION '请人工审阅后将apply_newversion2_models改为true，尚未执行';
    END IF;
    IF EXISTS (
        SELECT 1 FROM hidata_ai.ai_models m
        JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
        WHERE (m.code LIKE 'azure-gpt-image-%' OR m.code='gpt-6-astra') AND p.code <> 'azure_openai'
           OR m.code IN ('rayix-seedance-2-0','rayix-minimax-h3') AND p.code <> 'rayix'
    ) THEN
        RAISE EXCEPTION '现有模型code属于其他服务商，禁止自动覆盖';
    END IF;
END $$;
INSERT INTO hidata_ai.ai_providers (code,name,provider_type,config,status)
VALUES ('azure_openai','Azure OpenAI','api','{}'::jsonb,0),('rayix','RayiX','api','{}'::jsonb,0)
ON CONFLICT (code) DO NOTHING;
WITH catalog(provider_code,code,name,model_type,input_types,output_types) AS (VALUES
    ('azure_openai', 'gpt-6-astra', 'Azure GPT-6 Astra', 'text', '["text", "image"]'::jsonb, '["text"]'::jsonb),
    ('rayix', 'rayix-seedance-2-0', 'RayiX Seedance2.0', 'video', '["text", "image", "video", "audio"]'::jsonb, '["video"]'::jsonb),
    ('rayix', 'rayix-minimax-h3', 'RayiX MiniMax H3', 'video', '["text", "image", "video", "audio"]'::jsonb, '["video"]'::jsonb),
    ('azure_openai', 'azure-gpt-image-2-text-to-image', 'Azure gpt-image-2-text-to-image', 'image', '["text"]'::jsonb, '["image"]'::jsonb),
    ('azure_openai', 'azure-gpt-image-2-image-edit', 'Azure gpt-image-2-image-edit', 'image', '["text", "image"]'::jsonb, '["image"]'::jsonb),
    ('azure_openai', 'azure-gpt-image-2-5-text-to-image', 'Azure gpt-image-2-5-text-to-image', 'image', '["text"]'::jsonb, '["image"]'::jsonb),
    ('azure_openai', 'azure-gpt-image-2-5-image-edit', 'Azure gpt-image-2-5-image-edit', 'image', '["text", "image"]'::jsonb, '["image"]'::jsonb)
)
INSERT INTO hidata_ai.ai_models (provider_id,code,name,model_type,input_types,output_types,default_params,pricing_config,status)
SELECT p.id,c.code,c.name,c.model_type,c.input_types,c.output_types,'{}'::jsonb,'{}'::jsonb,0
FROM catalog c JOIN hidata_ai.ai_providers p ON p.code=c.provider_code
ON CONFLICT (code) DO NOTHING;
SELECT p.code AS provider,m.code,m.status,m.input_types,m.output_types,m.pricing_config
FROM hidata_ai.ai_models m JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
WHERE m.code IN ('gpt-6-astra','rayix-seedance-2-0','rayix-minimax-h3') OR m.code LIKE 'azure-gpt-image-%'
ORDER BY p.code,m.code;
COMMIT;
