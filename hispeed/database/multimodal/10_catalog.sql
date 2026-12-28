-- P0 | 仅独立站 v1。独立事务，重名即拒绝，不覆盖任何已有对象。
BEGIN;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
DO $$
BEGIN
    IF current_setting('server_version_num')::int < 160000
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR to_regclass('hidata_common.open_generations') IS NULL
       OR to_regclass('hidata_common.generate_tasks') IS NULL
       OR NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='hidata_common.user_point_accounts'::regclass
                      AND conname='ck_hispeed_wallet_nonnegative' AND convalidated)
    THEN RAISE EXCEPTION 'Need standalone v1, PG16+ and a validated wallet guard'; END IF;
END $$;
CREATE SCHEMA hs_mm;
COMMENT ON SCHEMA hs_mm IS 'hispeed-multimodal-v1';
REVOKE ALL ON SCHEMA hs_mm FROM PUBLIC;
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;


CREATE FUNCTION immutable_row() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    RAISE EXCEPTION 'Append-only relation %', TG_TABLE_NAME USING ERRCODE='55000';
END $$;

CREATE TABLE roles (
    code varchar(20) PRIMARY KEY, -- 继承站点角色编码或应用内角色名
    scope text NOT NULL CHECK (scope IN ('site','app')), -- 权限作用域
    title text NOT NULL, -- 显示名称
    UNIQUE(code,scope)
);
CREATE TABLE role_permissions (
    role_code varchar(20) REFERENCES roles, -- 授权角色
    permission_id bigint REFERENCES admin_permissions, -- 复用权限点主键
    PRIMARY KEY(role_code,permission_id)
);
CREATE TABLE application_members (
    application_id uuid REFERENCES open_applications, -- 归属应用
    user_id bigint REFERENCES users, -- 协作者账号
    role_code varchar(20) NOT NULL, -- 应用角色
    scope text GENERATED ALWAYS AS ('app'::text) STORED, -- 防止绑定站点管理角色
    joined_at timestamptz NOT NULL DEFAULT now(), -- 加入时间
    PRIMARY KEY(application_id,user_id),
    FOREIGN KEY(role_code,scope) REFERENCES roles(code,scope)
);
CREATE INDEX member_user ON application_members(user_id,application_id);

CREATE TABLE key_validity (
    key_id uuid PRIMARY KEY REFERENCES open_api_keys, -- 单个密钥，不随轮换继承
    expires_at timestamptz NOT NULL, -- 绝对失效时间
    created_at timestamptz NOT NULL DEFAULT now(), -- 设置时间
    CHECK(expires_at>created_at AND isfinite(expires_at))
);
CREATE TABLE key_policies (
    budget_id uuid PRIMARY KEY REFERENCES open_api_key_budgets, -- 密钥家族，换钥不重置
    revision bigint NOT NULL CHECK(revision>0), -- 变更时递增
    mode text NOT NULL CHECK(mode IN ('read','invoke')), -- 只读或允许调用
    restrict_models boolean NOT NULL DEFAULT true, -- 启用时空白名单拒绝所有模型
    restrict_ip boolean NOT NULL DEFAULT true, -- 启用时空网段集拒绝访问
    rpm integer CHECK(rpm>0), -- 每分钟最多新受理数
    concurrent_limit integer CHECK(concurrent_limit>0), -- 同时在途数
    daily_limit bigint CHECK(daily_limit>=0), -- UTC 自然日新受理笔数
    updated_at timestamptz NOT NULL DEFAULT now() -- 策略版本写入时间
);
CREATE TABLE key_networks (
    budget_id uuid REFERENCES key_policies, -- 策略家族
    network cidr, -- IPv4 或 IPv6 可信来源网段
    PRIMARY KEY(budget_id,network)
);
CREATE TABLE key_models (
    budget_id uuid REFERENCES key_policies, -- 策略家族
    publication_id bigint REFERENCES open_model_publications, -- 规范模型，不以别名授权
    PRIMARY KEY(budget_id,publication_id)
);
-- 用于 Key 调用及已登录 Key 回放。只核对新增约束及旧身份归属，不替代旧 scope 和对象权限。
CREATE FUNCTION key_permits(kid uuid, app uuid, pub bigint, client_ip inet, invoke boolean)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog,hs_mm,hidata_common,pg_temp AS $$
    SELECT EXISTS(
      SELECT FROM open_api_keys k JOIN open_applications a ON a.id=k.application_id
      JOIN users u ON u.id=a.owner_id
      LEFT JOIN key_validity v ON v.key_id=k.id
      LEFT JOIN open_api_key_budgets b ON b.id=k.budget_id
      LEFT JOIN key_policies p ON p.budget_id=b.id
      WHERE k.id=kid AND k.active AND k.application_id=app AND u.status=1
        AND (k.budget_id IS NULL OR b.application_id=app)
        AND (v.expires_at IS NULL OR v.expires_at>statement_timestamp())
        AND (p.budget_id IS NULL OR (
           (NOT invoke OR p.mode='invoke')
           AND (NOT p.restrict_models OR EXISTS(SELECT FROM key_models m WHERE m.budget_id=p.budget_id AND m.publication_id=pub))
           AND (NOT p.restrict_ip OR (client_ip IS NOT NULL
             AND masklen(client_ip)=CASE family(client_ip) WHEN 4 THEN 32 ELSE 128 END
             AND EXISTS(SELECT FROM key_networks n WHERE n.budget_id=p.budget_id AND client_ip <<= n.network)))
         ))
    )
$$;
REVOKE EXECUTE ON FUNCTION key_permits(uuid,uuid,bigint,inet,boolean) FROM PUBLIC;

CREATE TABLE model_aliases (
    alias varchar(100) PRIMARY KEY CHECK(alias ~ '^[a-z0-9][a-z0-9._-]{0,99}$'), -- 客户可见别名
    publication_id bigint NOT NULL REFERENCES open_model_publications, -- 唯一目标，禁止别名链
    enabled boolean NOT NULL DEFAULT false -- 是否可解析
);
CREATE INDEX alias_target ON model_aliases(publication_id);
CREATE TABLE modalities (
    code text PRIMARY KEY CHECK(code ~ '^[a-z][a-z0-9_]{0,39}$'), -- 可扩展的介质编码
    title text NOT NULL -- 介质名称
);
INSERT INTO modalities VALUES ('image','图片'),('audio','音频'),('video','视频'),('text','辅助文本或识别结果');
CREATE TABLE capabilities (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, -- 能力配置标识
    publication_id bigint NOT NULL, -- 对外模型
    version integer NOT NULL CHECK(version>0), -- 锁定已有发布版本
    family text NOT NULL CHECK(family IN ('image','audio','video','multimodal')), -- 业务分类，不代表输入输出
    operation text NOT NULL CHECK(operation ~ '^[a-z][a-z0-9_]{0,63}$'), -- 任务操作，如 asr、video_extend
    profile text NOT NULL DEFAULT 'default', -- 互斥输入组合的名称
    execution text NOT NULL CHECK(execution IN ('sync','async','stream')), -- 处理模式
    parameters jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(parameters)='object'), -- 该组合的附加参数约束
    enabled boolean NOT NULL DEFAULT false, -- 通过发布校验后启用
    UNIQUE(publication_id,version,operation,profile,execution),
    FOREIGN KEY(publication_id,version) REFERENCES open_model_publication_versions(publication_id,version)
);
CREATE TABLE ports (
    capability_id bigint REFERENCES capabilities, -- 所属能力组合
    direction text CHECK(direction IN ('in','out')), -- 输入或输出
    role text CHECK(role<>''), -- 语义槽位，如首帧、参考声或字幕
    modality text NOT NULL REFERENCES modalities, -- 该槽位承载的模态
    min_count integer NOT NULL DEFAULT 1 CHECK(min_count>=0), -- 最少件数，零为可选
    max_count integer NOT NULL DEFAULT 1 CHECK(max_count>0), -- 最多件数
    constraints_json jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(constraints_json)='object'), -- MIME、尺寸、秒数等可变上限
    PRIMARY KEY(capability_id,direction,role),
    CHECK(min_count<=max_count)
);
-- 能力先以草稿录入。启用时冻结规格，以新版本替换，停用仅影响新单。
CREATE FUNCTION check_profile() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,hs_mm,pg_temp AS $$
DECLARE c bigint;
BEGIN
    IF TG_TABLE_NAME='ports' THEN
        IF TG_OP='UPDATE' AND NEW.capability_id<>OLD.capability_id THEN RAISE EXCEPTION 'Cannot move a port'; END IF;
        c:=CASE WHEN TG_OP='DELETE' THEN OLD.capability_id ELSE NEW.capability_id END;
        IF (SELECT sealed FROM capabilities WHERE id=c FOR UPDATE) THEN RAISE EXCEPTION 'Sealed profile'; END IF;
        IF TG_OP='DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='UPDATE' AND OLD.sealed AND (to_jsonb(NEW)-'enabled')<>(to_jsonb(OLD)-'enabled')
        THEN RAISE EXCEPTION 'Create a new profile version'; END IF;
    IF NEW.enabled OR NEW.sealed THEN
        IF NOT EXISTS(SELECT FROM ports WHERE capability_id=NEW.id AND direction='in')
           OR NOT EXISTS(SELECT FROM ports WHERE capability_id=NEW.id AND direction='out' AND min_count>0)
           OR NOT EXISTS(SELECT FROM ports WHERE capability_id=NEW.id AND modality IN ('image','audio','video') AND min_count>0)
        THEN RAISE EXCEPTION 'Profile needs input, required output and mandatory media'; END IF;
        NEW.sealed:=true;
    END IF;
    RETURN NEW;
END $$;
ALTER TABLE capabilities ADD COLUMN sealed boolean NOT NULL DEFAULT false; -- 首次上架后规格永久封存
CREATE TRIGGER profile_gate BEFORE INSERT OR UPDATE ON capabilities FOR EACH ROW EXECUTE FUNCTION check_profile();
CREATE TRIGGER port_gate BEFORE INSERT OR UPDATE OR DELETE ON ports FOR EACH ROW EXECUTE FUNCTION check_profile();

CREATE TABLE provider_accounts (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, -- 上游租户或合同账号
    provider_id bigint NOT NULL REFERENCES ai_providers, -- 供应商
    account_code text NOT NULL, -- 非敏感合同别名
    enabled boolean NOT NULL DEFAULT false, -- 允许发起新任务
    UNIQUE(provider_id,account_code), UNIQUE(id,provider_id)
);
CREATE TABLE provider_models (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, -- 供应商产品标识
    provider_id bigint NOT NULL REFERENCES ai_providers, -- 供应商
    upstream_code text NOT NULL CHECK(upstream_code<>''), -- 上游模型名或部署名
    revision text NOT NULL, -- 上游版本，固定记录
    UNIQUE(provider_id,upstream_code,revision), UNIQUE(id,provider_id)
);
CREATE TABLE channels (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, -- 渠道配置修订标识
    provider_id bigint NOT NULL, -- 跨账号、模型同源性约束
    account_id bigint NOT NULL, -- 使用的上游账号
    code text NOT NULL, -- 区分地区或线路
    revision integer NOT NULL CHECK(revision>0), -- 轮换时追加新修订
    endpoint text NOT NULL CHECK(endpoint ~ '^https://[^/@?#[:space:]]+(/[^?#[:space:]]*)?$'), -- HTTPS 固定入口，不带查询令牌
    protocol text NOT NULL, -- 适配器协议代码
    secret_ref text, -- 外部密钥系统的版本化引用
    ciphertext bytea, -- 信封加密密文，含随机数及认证标签
    kek_version text, -- 加密主密钥版本引用
    state text NOT NULL DEFAULT 'disabled' CHECK(state IN ('enabled','draining','disabled')), -- 新单开关及排空
    UNIQUE(account_id,code,revision), UNIQUE(id,provider_id),
    FOREIGN KEY(account_id,provider_id) REFERENCES provider_accounts(id,provider_id),
    CHECK((secret_ref IS NOT NULL AND btrim(secret_ref)<>'' AND ciphertext IS NULL AND kek_version IS NULL)
       OR (secret_ref IS NULL AND ciphertext IS NOT NULL AND octet_length(ciphertext)>0 AND kek_version IS NOT NULL AND btrim(kek_version)<>''))
);
CREATE TABLE routes (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, -- 候选通道绑定
    capability_id bigint NOT NULL REFERENCES capabilities, -- 发布能力
    provider_id bigint NOT NULL, -- 同时约束渠道与供应商模型
    channel_id bigint NOT NULL, -- 指定渠道修订
    provider_model_id bigint NOT NULL, -- 上游模型修订
    priority smallint NOT NULL DEFAULT 100 CHECK(priority>=0), -- 越小越优先
    weight integer NOT NULL DEFAULT 1 CHECK(weight BETWEEN 1 AND 1000000), -- 同优先级流量权重
    parameter_map jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(parameter_map)='object'), -- 参数名映射白名单
    enabled boolean NOT NULL DEFAULT false, -- 是否加入候选
    FOREIGN KEY(channel_id,provider_id) REFERENCES channels(id,provider_id),
    FOREIGN KEY(provider_model_id,provider_id) REFERENCES provider_models(id,provider_id),
    UNIQUE(capability_id,channel_id,provider_model_id), UNIQUE(id,capability_id), UNIQUE(id,channel_id)
);
CREATE INDEX route_select ON routes(capability_id,priority,id) WHERE enabled;
CREATE INDEX route_channel ON routes(channel_id);
CREATE TABLE channel_health (
    channel_id bigint PRIMARY KEY REFERENCES channels, -- 渠道修订
    state text NOT NULL CHECK(state IN ('healthy','open','half_open','degraded')), -- 熔断及恢复状态
    consecutive_failures integer NOT NULL DEFAULT 0 CHECK(consecutive_failures>=0), -- 连续错误
    latency_ms integer CHECK(latency_ms>=0), -- 近期延迟估值
    probe_after timestamptz, -- 允许下次试探时间
    observed_at timestamptz NOT NULL DEFAULT now(), -- 最新采样时间
    CHECK(state<>'open' OR probe_after IS NOT NULL)
);
CREATE TABLE audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, -- 审计事件序号
    actor_id bigint REFERENCES users, -- 操作人，系统执行可为空
    source text NOT NULL, -- API、worker、管理端等来源
    event text NOT NULL, -- 上下架、改价、登录、故障、轮换等动作
    object_type text NOT NULL, -- 被操作对象类别
    object_id text NOT NULL, -- 对象主键的文本表示
    channel_id bigint REFERENCES channels, -- 可检索的故障或变更渠道
    error_code text, -- 安全错误分类
    changes jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(changes)='object'), -- 脱敏变更差异、旧新版本号
    occurred_at timestamptz NOT NULL DEFAULT now() -- 事件时间
);
CREATE INDEX audit_object ON audit_events(object_type,object_id,occurred_at DESC);
CREATE INDEX channel_faults ON audit_events(channel_id,occurred_at DESC) WHERE channel_id IS NOT NULL;
CREATE TRIGGER no_audit_edit BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE FUNCTION guard_binding() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF (to_jsonb(NEW)-TG_ARGV)<>(to_jsonb(OLD)-TG_ARGV) THEN RAISE EXCEPTION 'Create a new binding'; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER lock_route BEFORE UPDATE ON routes FOR EACH ROW EXECUTE FUNCTION guard_binding('enabled','weight','priority');
CREATE TRIGGER lock_channel BEFORE UPDATE ON channels FOR EACH ROW EXECUTE FUNCTION guard_binding('state');
CREATE TRIGGER lock_account BEFORE UPDATE ON provider_accounts FOR EACH ROW EXECUTE FUNCTION guard_binding('enabled');
CREATE TRIGGER lock_model BEFORE UPDATE ON provider_models FOR EACH ROW EXECUTE FUNCTION immutable_row();
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA hs_mm FROM PUBLIC;
COMMIT;
