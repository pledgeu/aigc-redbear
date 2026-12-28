-- 未执行。仅在决定将当前数据库切换到本次新版精准字幕后端时使用。
-- 若 app 仍供旧版自动字幕代码使用，不要对该库执行本脚本。
-- 各库独立备份、审阅；现有价格保留，但不代表价格已适合新供应商接口。
BEGIN;
SET LOCAL hidata.apply_precision_subtitle_config = 'false';
DO $$
BEGIN
  IF current_database() <> 'app' THEN
    RAISE EXCEPTION '当前库不在两个目标库中';
  END IF;
  IF current_setting('hidata.apply_precision_subtitle_config', true) IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION '须先确认新版后端部署及价格，再将开关改为true';
  END IF;
  IF (SELECT count(*) FROM hidata_ai.ai_models m
      JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
      WHERE m.code='video-subtitle-erase' AND p.code='wavespeed' AND m.model_type='video') <> 1 THEN
    RAISE EXCEPTION '须先审核或创建wavespeed视频字幕模型，拒绝更改其他配置';
  END IF;
END $$;
SELECT current_database() AS database_name,m.code,m.status,m.default_params,m.pricing_config
FROM hidata_ai.ai_models m WHERE m.code='video-subtitle-erase';
-- 新处理器仅接受owned video+mask，不接受auto_detect、frame_rate等普通参数。
-- 先禁用，避免未经核价的旧模型立即向真实供应商发起新协议任务。
UPDATE hidata_ai.ai_models m
SET default_params='{}'::jsonb,status=0,
    input_types=(SELECT jsonb_agg(DISTINCT value)
                 FROM jsonb_array_elements(COALESCE(m.input_types,'[]'::jsonb) || '["video","image"]'::jsonb)),
    updated_at=CURRENT_TIMESTAMP
FROM hidata_ai.ai_providers p
WHERE m.provider_id=p.id AND p.code='wavespeed' AND m.code='video-subtitle-erase' AND m.model_type='video';
SELECT current_database() AS database_name,m.code,m.status,m.input_types,m.default_params,m.pricing_config
FROM hidata_ai.ai_models m WHERE m.code='video-subtitle-erase';
COMMIT;
-- 用户随后在管理页审核真实端点/视频输入/蒙版能力/价格并显式启用。
-- 此脚本不写用户作品或账务，不创建凭据，不自动启用，不触发真实AI任务。
