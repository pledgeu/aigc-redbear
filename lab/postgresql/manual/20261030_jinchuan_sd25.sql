-- SD2.5 / FullCup: run against the intended environment after configuring its API key.
-- Copies current SD2.5 prices and the canvas tariff; never changes the original model.
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM hidata_ai.ai_models
        WHERE code = 'doubao-seedance-2-5'
          AND pricing_config->'quote_rule'->>'strategy' = 'video_duration'
          AND pricing_config->>'enabled' = 'true'
    ) THEN
        RAISE EXCEPTION 'Existing SD2.5 duration pricing is missing or disabled';
    END IF;
    IF EXISTS (
        SELECT 1 FROM hidata_ai.ai_models m
        LEFT JOIN hidata_ai.ai_providers p ON p.id = m.provider_id
        WHERE m.code = 'jinchuan-seedance-2-5' AND p.code IS DISTINCT FROM 'jinchuan'
    ) THEN
        RAISE EXCEPTION 'jinchuan-seedance-2-5 belongs to another provider';
    END IF;
END $$;

INSERT INTO hidata_ai.ai_providers
    (code, name, provider_type, config, status, created_at, updated_at)
VALUES ('jinchuan', 'FullCup AI', 'api', '{}'::jsonb, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
ON CONFLICT (code) DO NOTHING;

INSERT INTO hidata_ai.ai_models
    (provider_id, code, name, model_type, input_types, output_types,
     default_params, pricing_config, status, created_at, updated_at)
SELECT p.id, 'jinchuan-seedance-2-5', 'SD2.5', 'video',
       '["text","image","video","audio"]'::jsonb, '["video"]'::jsonb,
       '{"resolution":"720p","ratio":"16:9","duration":5,"generate_audio":true}'::jsonb,
       -- FullCup publishes no token usage: settle using the same retail quote.
       jsonb_set(source.pricing_config, '{settlement_rule}',
                 source.pricing_config->'quote_rule' || '{"usage_output_duration_field":"usage.requested_video_duration"}'::jsonb),
       1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
FROM hidata_ai.ai_models source CROSS JOIN hidata_ai.ai_providers p
WHERE source.code = 'doubao-seedance-2-5' AND p.code = 'jinchuan'
ON CONFLICT (code) DO NOTHING;

-- Keys follow module_pricing_service.tariff_key. Preserve target admin overrides
-- on re-run, including any already-configured model status/visibility/pricing.
INSERT INTO hidata_common.system_configs
    (config_key, config_value, description, is_public, status, created_at, updated_at)
SELECT 'module_pricing:' || left(encode(sha256(convert_to('canvas:jinchuan-seedance-2-5', 'UTF8')), 'hex'), 40),
       CASE WHEN jsonb_typeof(source.config_value->'cost_config'->'quote_rule') = 'object'
            THEN jsonb_set(source.config_value, '{cost_config,settlement_rule}',
                           CASE WHEN source.config_value->'cost_config'->'quote_rule'->>'strategy' = 'video_duration'
                                THEN source.config_value->'cost_config'->'quote_rule' ||
                                     '{"usage_output_duration_field":"usage.requested_video_duration"}'::jsonb
                                ELSE source.config_value->'cost_config'->'quote_rule' END)
            ELSE source.config_value END,
       'SD2.5: inherited existing Seedance 2.5 module tariff',
       source.is_public, source.status, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
FROM hidata_common.system_configs source
WHERE source.config_key = 'module_pricing:' || left(encode(sha256(convert_to('canvas:doubao-seedance-2-5', 'UTF8')), 'hex'), 40)
ON CONFLICT (config_key) DO NOTHING;

COMMIT;
