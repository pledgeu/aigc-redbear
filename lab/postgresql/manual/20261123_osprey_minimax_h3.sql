-- 枭毅 API MiniMax H3 接入目录（手动 SQL，默认禁用）
--
-- 执行前请确认：
--   1. AIEND 已配置 OSPREY_ENDPOINT / OSPREY_API_KEY；
--   2. 枭毅 API 账户已确认 MiniMax-H3 额度与当前业务价格；
--   3. 执行后在管理后台「模型服务商策略」中启用 osprey。
--
-- 本脚本不写入密钥、不覆盖已有模型、不自动切换现有 MiniMax H3 路由。
BEGIN;

INSERT INTO hidata_ai.ai_providers
    (code, name, provider_type, config, status, created_at, updated_at)
VALUES
    ('osprey', '枭毅 API', 'api', '{}'::jsonb, 0, now(), now())
ON CONFLICT (code) DO NOTHING;

INSERT INTO hidata_ai.ai_models
    (provider_id, code, name, model_type, input_types, output_types,
     default_params, pricing_config, status, created_at, updated_at)
SELECT
    p.id,
    'osprey-minimax-h3',
    'MiniMax H3（枭毅 API）',
    'video',
    '["text", "image", "video", "audio"]'::jsonb,
    '["video"]'::jsonb,
    '{"duration": 5, "resolution": "2k", "ratio": "16:9"}'::jsonb,
    '{}'::jsonb,
    0,
    now(),
    now()
FROM hidata_ai.ai_providers p
WHERE p.code = 'osprey'
ON CONFLICT (code) DO NOTHING;

SELECT p.code AS provider, m.code, m.name, m.status,
       m.input_types, m.output_types, m.default_params
FROM hidata_ai.ai_models m
JOIN hidata_ai.ai_providers p ON p.id = m.provider_id
WHERE p.code = 'osprey' AND m.code = 'osprey-minimax-h3';

COMMIT;
