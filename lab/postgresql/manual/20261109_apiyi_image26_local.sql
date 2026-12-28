-- Local development catalog. Use the local Image2.5 base tariff as a test fixture
-- for Canvas quoting. Production pricing must be set independently.
BEGIN;
INSERT INTO hidata_ai.ai_providers (code, name, provider_type, config, status, created_at, updated_at)
VALUES ('apiyi', 'API易', 'api', '{}'::jsonb, 1, now(), now())
ON CONFLICT (code) DO NOTHING;

INSERT INTO hidata_ai.ai_models
    (provider_id, code, name, model_type, input_types, output_types,
     default_params, pricing_config, status, created_at, updated_at)
SELECT provider.id, model.code, model.name, 'image', model.inputs, '["image"]'::jsonb,
       '{"size":"1k","quality":"medium","output_format":"png"}'::jsonb,
       template.pricing_config || jsonb_build_object(
           'provider_price_source', '本地联调沿用 Image2.5 模型计价配置',
           'provider_price_version', 'local-image26-test'
       ), 1, now(), now()
FROM hidata_ai.ai_providers AS provider
CROSS JOIN (VALUES
    ('gpt-image-2-6-text-to-image', 'Image2.6 文生图', '["text"]'::jsonb),
    ('gpt-image-2-6-image-edit', 'Image2.6 图生图', '["text","image"]'::jsonb)
) AS model(code, name, inputs)
JOIN hidata_ai.ai_models AS template
    ON template.code = replace(model.code, 'image-2-6-', 'image-2-5-')
    AND template.pricing_config->>'enabled' = 'true'
WHERE provider.code = 'apiyi'
ON CONFLICT (code) DO NOTHING;

DO $$
BEGIN
    IF (SELECT count(*) FROM hidata_ai.ai_models m
        JOIN hidata_ai.ai_providers p ON p.id = m.provider_id
        WHERE p.code = 'apiyi' AND m.code IN ('gpt-image-2-6-text-to-image','gpt-image-2-6-image-edit')) <> 2 THEN
        RAISE EXCEPTION 'Missing configured local Image2.5 base tariffs or conflicting Image2.6 model provider';
    END IF;
END $$;
COMMIT;
