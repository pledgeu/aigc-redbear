-- Register Vega Video Pro 1.0 / 1.5 using the existing Tencent VOD credentials.
-- SUPERSEDED for deployment: the user approved 100 points per video on 2026-11-02.
-- Use python -m scripts.register_vega --apply to register fixed quote/settlement
-- and module tariffs atomically. This historical SQL only registers the models.
-- No prices or module tariffs are created or copied, as requested.
-- Apply to the intended environment during deployment, not automatically.
-- Paid business requests still require an administrator-configured tariff;
-- empty pricing is NOT a free-generation policy. Direct AIEND calls are ready.
BEGIN;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM hidata_ai.ai_models m
        LEFT JOIN hidata_ai.ai_providers p ON p.id = m.provider_id
        WHERE m.code IN ('wand-vega-video-1-0-pro', 'wand-vega-video-1-5-pro')
          AND p.code IS DISTINCT FROM 'tencent_vod'
    ) THEN
        RAISE EXCEPTION 'Vega Video Pro model code belongs to another provider';
    END IF;
END $$;

INSERT INTO hidata_ai.ai_providers
    (code, name, provider_type, config, status, created_at, updated_at)
VALUES ('tencent_vod', '腾讯云 VOD', 'api', '{}'::jsonb, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT (code) DO NOTHING;

INSERT INTO hidata_ai.ai_models
    (provider_id, code, name, model_type, input_types, output_types,
     default_params, pricing_config, status, created_at, updated_at)
SELECT p.id, model.code, model.name, 'video',
       '["text","image","video","audio"]'::jsonb, '["video"]'::jsonb,
       '{"resolution":"720p","ratio":"16:9","duration":5,"generate_audio":true}'::jsonb,
       '{}'::jsonb, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
FROM hidata_ai.ai_providers p
CROSS JOIN (VALUES
    ('wand-vega-video-1-0-pro', 'Vega Video Pro 1.0'),
    ('wand-vega-video-1-5-pro', 'Vega Video Pro 1.5')
) AS model(code, name)
WHERE p.code = 'tencent_vod'
-- Preserve all existing settings on rerun, especially administrator pricing.
ON CONFLICT (code) DO NOTHING;

COMMIT;
