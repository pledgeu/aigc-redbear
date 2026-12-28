-- 手动执行，未运行；连接 app 审核执行。
-- 默认不开启AUTH_SESSIONS_ENABLED。先备份、建表、配置独立强密钥，再在测试环境启用。
BEGIN;
SET LOCAL hidata.apply_auth_sessions = 'false';
DO $$
BEGIN
  IF current_database() <> 'app' THEN
    RAISE EXCEPTION '目标库不在允许清单';
  END IF;
  IF current_setting('hidata.apply_auth_sessions',true) IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION '请人工审阅后将apply_auth_sessions改为true；尚未执行';
  END IF;
  IF to_regclass('hidata_common.users') IS NULL THEN
    RAISE EXCEPTION '缺少hidata_common.users，禁止创建错误归属的会话表';
  END IF;
END $$;
CREATE TABLE IF NOT EXISTS hidata_common.auth_sessions (
  id uuid PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES hidata_common.users(id) ON DELETE CASCADE,
  refresh_token_hash varchar(64) NOT NULL,
  previous_refresh_token_hash varchar(64),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  user_agent varchar(255) NOT NULL DEFAULT '',
  ip_address inet,
  expires_at timestamptz NOT NULL,
  last_seen_at timestamptz NOT NULL,
  rotated_at timestamptz,
  mfa_verified_at timestamptz,
  revoked_at timestamptz,
  revoke_reason varchar(64) NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
-- 已有表必须与服务模型兼容。发现缺列先停止，不能把IF NOT EXISTS当完整结构迁移。
DO $$
DECLARE missing_column text;
BEGIN
 SELECT expected.name INTO missing_column
 FROM unnest(ARRAY['id','user_id','refresh_token_hash','previous_refresh_token_hash','version','user_agent','ip_address','expires_at','last_seen_at','rotated_at','mfa_verified_at','revoked_at','revoke_reason','created_at','updated_at']) expected(name)
 WHERE NOT EXISTS (SELECT 1 FROM information_schema.columns c WHERE c.table_schema='hidata_common' AND c.table_name='auth_sessions' AND c.column_name=expected.name) LIMIT 1;
 IF missing_column IS NOT NULL THEN RAISE EXCEPTION '已有auth_sessions缺列 %，需另审增量DDL',missing_column; END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_auth_session_user_active ON hidata_common.auth_sessions(user_id,revoked_at);
CREATE INDEX IF NOT EXISTS idx_auth_session_expires ON hidata_common.auth_sessions(expires_at);
COMMIT;
-- 启用后旧无sid访问令牌失效，用户需重新登录；回滚先停用开关，不删除表或历史审计。
