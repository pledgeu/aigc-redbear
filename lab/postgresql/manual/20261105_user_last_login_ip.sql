-- 手动执行：先添加字段，再发布包含 last_login_ip 的后端代码。
-- 历史会话 IP 会随令牌刷新而变化，不能用于回填最后登录 IP。
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
ALTER TABLE hidata_common.users ADD COLUMN IF NOT EXISTS last_login_ip inet;
COMMENT ON COLUMN hidata_common.users.last_login_ip IS '最后一次成功登录的客户端 IP；令牌刷新不更新';
COMMIT;
