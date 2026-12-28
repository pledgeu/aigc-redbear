-- 未执行。连接 app ，备份审核后手动执行。
-- 只创建禁用服务商和模型；不写密钥、不编造价格、不覆盖既有配置。
BEGIN;
SET LOCAL hidata.apply_nv2_tencent_catalog = 'false';
DO $$
BEGIN
 IF current_database() <> 'app' THEN
   RAISE EXCEPTION '目标数据库不在允许清单中';
 END IF;
 IF current_setting('hidata.apply_nv2_tencent_catalog',true) IS DISTINCT FROM 'true' THEN
   RAISE EXCEPTION '先备份与人工审阅，再将apply_nv2_tencent_catalog改为true';
 END IF;
 IF EXISTS (SELECT 1 FROM hidata_ai.ai_models m LEFT JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
 WHERE m.code IN ('hy-image-3-0','hy-image-3-5-preview','tencent-minimax-h3','tencent-minimax-h3-max','hy-video-1-5')
 AND p.code IS DISTINCT FROM 'tencent_tokenhub') THEN
   RAISE EXCEPTION '同编码绑定其他服务商，拒绝覆盖';
 END IF;
END $$;
INSERT INTO hidata_ai.ai_providers(code,name,provider_type,config,status,created_at,updated_at)
VALUES ('tencent_tokenhub','腾讯云TokenHub','api','{}'::jsonb,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
ON CONFLICT(code) DO NOTHING;
INSERT INTO hidata_ai.ai_models(provider_id,code,name,model_type,input_types,output_types,default_params,pricing_config,status,created_at,updated_at)
SELECT p.id,v.code,v.name,v.kind,v.inputs::jsonb,v.outputs::jsonb,'{}'::jsonb,'{}'::jsonb,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP
FROM hidata_ai.ai_providers p CROSS JOIN (VALUES
 ('hy-image-3-0','Hy Image 3.0','image','["text","image"]','["image"]'),
 ('hy-image-3-5-preview','Hy Image 3.5 Preview','image','["text","image"]','["image"]'),
 ('tencent-minimax-h3','腾讯 MiniMax H3','video','["text","image","video","audio"]','["video"]'),
 ('tencent-minimax-h3-max','腾讯 MiniMax H3 Max','video','["text","image","video","audio"]','["video"]'),
 ('hy-video-1-5','Hy Video 1.5','video','["text","image"]','["video"]')
) v(code,name,kind,inputs,outputs)
WHERE p.code='tencent_tokenhub'
ON CONFLICT(code) DO NOTHING;
SELECT m.code,p.code AS provider,m.status,m.default_params,m.pricing_config
FROM hidata_ai.ai_models m JOIN hidata_ai.ai_providers p ON p.id=m.provider_id WHERE p.code='tencent_tokenhub';
COMMIT;
-- 之后人工在管理页配置经审核的真实价格/供应商能力，再显式启用。
-- 不执行来源register_tencent脚本，不自动同步历史账务或用户作品。
