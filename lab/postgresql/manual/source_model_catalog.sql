-- 未执行。备份后连接 app 审阅执行。
-- 仅追加禁用目录记录；不启用模型、不配置密钥、不覆盖既有价目/参数。
BEGIN;
SET LOCAL hidata.apply_source_catalog = 'false';
DO $$
BEGIN
  IF current_database() <> 'app' THEN
    RAISE EXCEPTION '当前数据库不在两个目标库中，拒绝执行';
  END IF;
  IF current_setting('hidata.apply_source_catalog', true) IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION '请人工审阅后将 apply_source_catalog 改为 true';
  END IF;
  IF EXISTS (
    SELECT 1 FROM (VALUES ('wavespeed'),('huoshanfangzhou'),('alibailian')) v(code)
    WHERE NOT EXISTS (SELECT 1 FROM hidata_ai.ai_providers p WHERE p.code=v.code)
  ) THEN
    RAISE EXCEPTION '缺少必要服务商，请先在管理页审核配置；本脚本不创建凭据';
  END IF;
  IF EXISTS (
    SELECT 1 FROM hidata_ai.ai_models m
    LEFT JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
    JOIN (VALUES
      ('doubao-seedream-5-0-pro','huoshanfangzhou'),
      ('gpt-image-2-5-text-to-image','wavespeed'),
      ('gpt-image-2-5-image-edit','wavespeed'),
      ('wan3-0-video','alibailian')
    ) v(code,provider) ON v.code=m.code
    WHERE p.code IS DISTINCT FROM v.provider
  ) THEN
    RAISE EXCEPTION '模型编码已绑定其他服务商，拒绝覆盖';
  END IF;
END $$;
INSERT INTO hidata_ai.ai_models
  (provider_id,code,name,model_type,input_types,output_types,default_params,
   pricing_config,status,created_at,updated_at)
SELECT p.id,v.code,v.name,v.kind,v.inputs::jsonb,v.outputs::jsonb,
  '{}'::jsonb,'{}'::jsonb,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP
FROM (VALUES
  ('huoshanfangzhou','doubao-seedream-5-0-pro','Seedream 5.0 Pro','image','["text","image"]','["image"]'),
  ('wavespeed','gpt-image-2-5-text-to-image','Image 2.5 文生图','image','["text"]','["image"]'),
  ('wavespeed','gpt-image-2-5-image-edit','Image 2.5 图片编辑','image','["text","image"]','["image"]'),
  ('alibailian','wan3-0-video','Wan 3.0 视频','video','["text","image","video","audio"]','["video"]')
) v(provider,code,name,kind,inputs,outputs)
JOIN hidata_ai.ai_providers p ON p.code=v.provider
ON CONFLICT (code) DO NOTHING;
SELECT m.code,p.code AS provider,m.status,m.input_types,m.default_params,m.pricing_config
FROM hidata_ai.ai_models m JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
WHERE m.code IN ('doubao-seedream-5-0-pro','gpt-image-2-5-text-to-image','gpt-image-2-5-image-edit','wan3-0-video');
COMMIT;
-- 人工审核真实pricing_config、AIEND model_env及供应商开通情况后再在管理页启用。
