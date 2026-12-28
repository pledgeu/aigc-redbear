-- 在 app 数据库中手动执行。
-- 手动 SQL：本脚本未执行。只适用现有目标 hidata_ai.ai_models/hidata_ai.ai_providers 表。
-- 先备份并核对当前库及 provider/model 数据；不要对来源旧表布局运行。
-- 将下面 false 改成 true 才允许执行。新增工具全部 status=0，价格不编造。
-- 脚本不修改已有工具模型，不清空已有价格/参数，不自动启用生产能力。
BEGIN;
SET LOCAL hidata.apply_canvas_catalog = 'false';
DO $$
BEGIN
  IF current_database() <> 'app' THEN
    RAISE EXCEPTION '当前数据库不在已核对的目标库中，拒绝执行';
  END IF;
  IF current_setting('hidata.apply_canvas_catalog', true) IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION '请人工审阅后将 apply_canvas_catalog 改为 true；未执行目录变更';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM hidata_ai.ai_providers WHERE code='wavespeed') THEN
    RAISE EXCEPTION '缺少 wavespeed 服务商，请先在现有管理页审阅配置；本脚本不创建凭据';
  END IF;
  IF EXISTS (
    SELECT 1 FROM hidata_ai.ai_models m LEFT JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
    WHERE m.code IN ('ws-image-upscale-crisp','ws-image-edit-qwen','ws-image-erase',
      'ws-image-outpaint','ws-image-layered','ws-image-remove-background','video-subtitle-erase')
      AND p.code IS DISTINCT FROM 'wavespeed'
  ) THEN
    RAISE EXCEPTION '已有工具模型编码绑定其他服务商，拒绝自动覆盖';
  END IF;
END $$;

INSERT INTO hidata_ai.ai_models
  (provider_id,code,name,model_type,input_types,output_types,default_params,
   pricing_config,status,created_at,updated_at)
SELECT p.id,v.code,v.name,v.kind,v.inputs::jsonb,v.outputs::jsonb,
  '{}'::jsonb,'{}'::jsonb,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP
FROM hidata_ai.ai_providers p CROSS JOIN (VALUES
  ('ws-image-upscale-crisp','WaveSpeed Recraft 高清','image','["image"]','["image"]'),
  ('ws-image-edit-qwen','WaveSpeed Qwen 编辑','image','["image"]','["image"]'),
  ('ws-image-erase','WaveSpeed 精准蒙版擦除','image','["image"]','["image"]'),
  ('ws-image-outpaint','WaveSpeed 扩图','image','["image"]','["image"]'),
  ('ws-image-layered','WaveSpeed Qwen PNG 分层','image','["image"]','["image"]'),
  ('ws-image-remove-background','WaveSpeed 去背景','image','["image"]','["image"]'),
  ('video-subtitle-erase','WaveSpeed 精准字幕修复','video','["video","image"]','["video"]')
) v(code,name,kind,inputs,outputs)
WHERE p.code='wavespeed'
ON CONFLICT (code) DO NOTHING;

-- 已有 v4 字幕模型保留原状态、价格和参数，只追加必需的 image 输入。
-- 输入元数据增量不代表定价/default_params 已符合新处理器；仍需管理页复核。
UPDATE hidata_ai.ai_models m
SET input_types=m.input_types || '["image"]'::jsonb,
    updated_at=CURRENT_TIMESTAMP
FROM hidata_ai.ai_providers p
WHERE m.provider_id=p.id AND p.code='wavespeed'
  AND m.code='video-subtitle-erase' AND m.model_type='video'
  AND NOT m.input_types @> '["image"]'::jsonb;

-- 看图只给现有 Seed2.1Pro 追加 image 输入，保留原状态/售价/其他输入类型。
-- 若模型不存在，本条影响0行，需由管理员先审阅原文本模型注册配置。
UPDATE hidata_ai.ai_models m
SET input_types=COALESCE(m.input_types,'[]'::jsonb)||'["image"]'::jsonb,
    updated_at=CURRENT_TIMESTAMP
FROM hidata_ai.ai_providers p
WHERE m.provider_id=p.id AND p.code='huoshanfangzhou'
  AND m.code='doubao-seed-2-1-pro'
  AND NOT COALESCE(m.input_types,'[]'::jsonb) @> '["image"]'::jsonb;

SELECT m.code,m.model_type,m.input_types,m.output_types,m.default_params,
  m.pricing_config,m.status,p.code AS provider
FROM hidata_ai.ai_models m LEFT JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
WHERE m.code LIKE 'ws-image-%' OR m.code IN ('video-subtitle-erase','doubao-seed-2-1-pro')
ORDER BY m.code;
COMMIT;

-- 后续人工操作：现有管理页逐项填写经审核的真实 pricing_config 后再启用。
-- 不提供 status=1 + 空售价的快捷 SQL，防止把未定价功能投入生产。
-- AIEND seven model_env 和服务间 secret/FFmpeg/OSS 见 CANVAS_AI_COMPLETION.md。
