-- DROP SCHEMA public;

CREATE SCHEMA public AUTHORIZATION pg_database_owner;

COMMENT ON SCHEMA public IS 'standard public schema';

-- DROP SEQUENCE public.admin_permissions_id_seq;

CREATE SEQUENCE public.admin_permissions_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.admin_role_permissions_id_seq;

CREATE SEQUENCE public.admin_role_permissions_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.ai_models_id_seq;

CREATE SEQUENCE public.ai_models_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.ai_providers_id_seq;

CREATE SEQUENCE public.ai_providers_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.canvas_workflows_id_seq;

CREATE SEQUENCE public.canvas_workflows_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.files_id_seq;

CREATE SEQUENCE public.files_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.generate_task_outputs_id_seq;

CREATE SEQUENCE public.generate_task_outputs_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.generate_tasks_id_seq;

CREATE SEQUENCE public.generate_tasks_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.generation_outbox_id_seq;

CREATE SEQUENCE public.generation_outbox_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.operation_logs_id_seq;

CREATE SEQUENCE public.operation_logs_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.orders_id_seq;

CREATE SEQUENCE public.orders_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.payments_id_seq;

CREATE SEQUENCE public.payments_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.plans_id_seq;

CREATE SEQUENCE public.plans_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.point_transactions_id_seq;

CREATE SEQUENCE public.point_transactions_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.system_configs_id_seq;

CREATE SEQUENCE public.system_configs_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.user_assets_id_seq;

CREATE SEQUENCE public.user_assets_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.user_point_accounts_id_seq;

CREATE SEQUENCE public.user_point_accounts_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.user_profiles_id_seq;

CREATE SEQUENCE public.user_profiles_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.user_subscriptions_id_seq;

CREATE SEQUENCE public.user_subscriptions_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- DROP SEQUENCE public.users_id_seq;

CREATE SEQUENCE public.users_id_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 9223372036854775807
    START 1
    CACHE 1
    NO CYCLE;
-- public.admin_permissions definition

-- Drop table

-- DROP TABLE public.admin_permissions;

CREATE TABLE public.admin_permissions
(
    id          bigserial                 NOT NULL,
    code        varchar(100)              NOT NULL,
    "name"      varchar(100)              NOT NULL,
    description text                      NULL,
    created_at  timestamptz DEFAULT now() NOT NULL,
    CONSTRAINT admin_permissions_pkey PRIMARY KEY (id),
    CONSTRAINT uk_admin_permissions_code UNIQUE (code)
);
COMMENT ON TABLE public.admin_permissions IS '后台权限点表';

-- Column comments

COMMENT ON COLUMN public.admin_permissions.id IS '权限ID';
COMMENT ON COLUMN public.admin_permissions.code IS '权限编码';
COMMENT ON COLUMN public.admin_permissions."name" IS '权限名称';
COMMENT ON COLUMN public.admin_permissions.description IS '权限说明';
COMMENT ON COLUMN public.admin_permissions.created_at IS '创建时间';


-- public.admin_role_permissions definition

-- Drop table

-- DROP TABLE public.admin_role_permissions;

CREATE TABLE public.admin_role_permissions
(
    id              bigserial                 NOT NULL,
    "role"          varchar(50)               NOT NULL,
    permission_code varchar(100)              NOT NULL,
    created_at      timestamptz DEFAULT now() NOT NULL,
    CONSTRAINT admin_role_permissions_pkey PRIMARY KEY (id),
    CONSTRAINT uk_admin_role_permissions UNIQUE (role, permission_code)
);
CREATE INDEX idx_admin_role_permissions_role ON public.admin_role_permissions USING btree (role);
COMMENT ON TABLE public.admin_role_permissions IS '后台角色权限关系表';

-- Column comments

COMMENT ON COLUMN public.admin_role_permissions.id IS '关系ID';
COMMENT ON COLUMN public.admin_role_permissions."role" IS '后台角色：admin/operator等';
COMMENT ON COLUMN public.admin_role_permissions.permission_code IS '权限编码，逻辑关联 admin_permissions.code';
COMMENT ON COLUMN public.admin_role_permissions.created_at IS '创建时间';


-- public.ai_models definition

-- Drop table

-- DROP TABLE public.ai_models;

CREATE TABLE public.ai_models
(
    id             bigserial                       NOT NULL,
    provider_id    int8                            NULL,
    code           varchar(100)                    NOT NULL,
    "name"         varchar(100)                    NOT NULL,
    model_type     varchar(50)                     NOT NULL,
    input_types    jsonb       DEFAULT '[]'::jsonb NOT NULL,
    output_types   jsonb       DEFAULT '[]'::jsonb NOT NULL,
    default_params jsonb       DEFAULT '{}'::jsonb NOT NULL,
    pricing_config jsonb       DEFAULT '{}'::jsonb NOT NULL,
    status         int2        DEFAULT 1           NOT NULL,
    created_at     timestamptz DEFAULT now()       NOT NULL,
    updated_at     timestamptz DEFAULT now()       NOT NULL,
    CONSTRAINT ai_models_pkey PRIMARY KEY (id),
    CONSTRAINT uk_ai_models_code UNIQUE (code)
);
CREATE INDEX idx_ai_models_model_type ON public.ai_models USING btree (model_type);
CREATE INDEX idx_ai_models_provider_id ON public.ai_models USING btree (provider_id);
CREATE INDEX idx_ai_models_status ON public.ai_models USING btree (status);
COMMENT ON TABLE public.ai_models IS 'AI模型配置表';

-- Column comments

COMMENT ON COLUMN public.ai_models.id IS '模型ID';
COMMENT ON COLUMN public.ai_models.provider_id IS '服务商ID，逻辑关联 ai_providers.id';
COMMENT ON COLUMN public.ai_models.code IS '模型编码';
COMMENT ON COLUMN public.ai_models."name" IS '模型名称';
COMMENT ON COLUMN public.ai_models.model_type IS '模型类型：text/image/video/audio/embedding/multimodal';
COMMENT ON COLUMN public.ai_models.input_types IS '支持的输入类型JSON数组';
COMMENT ON COLUMN public.ai_models.output_types IS '支持的输出类型JSON数组';
COMMENT ON COLUMN public.ai_models.default_params IS '默认生成参数JSON';
COMMENT ON COLUMN public.ai_models.pricing_config IS '计费配置JSON';
COMMENT ON COLUMN public.ai_models.status IS '状态：1启用，2禁用';
COMMENT ON COLUMN public.ai_models.created_at IS '创建时间';
COMMENT ON COLUMN public.ai_models.updated_at IS '更新时间';


-- public.ai_providers definition

-- Drop table

-- DROP TABLE public.ai_providers;

CREATE TABLE public.ai_providers
(
    id            bigserial                       NOT NULL,
    code          varchar(50)                     NOT NULL,
    "name"        varchar(100)                    NOT NULL,
    provider_type varchar(50)                     NULL,
    config        jsonb       DEFAULT '{}'::jsonb NOT NULL,
    status        int2        DEFAULT 1           NOT NULL,
    created_at    timestamptz DEFAULT now()       NOT NULL,
    updated_at    timestamptz DEFAULT now()       NOT NULL,
    CONSTRAINT ai_providers_pkey PRIMARY KEY (id),
    CONSTRAINT uk_ai_providers_code UNIQUE (code)
);
COMMENT ON TABLE public.ai_providers IS 'AI模型服务商表';

-- Column comments

COMMENT ON COLUMN public.ai_providers.id IS '服务商ID';
COMMENT ON COLUMN public.ai_providers.code IS '服务商编码：openai/aliyun/zhipu/local等';
COMMENT ON COLUMN public.ai_providers."name" IS '服务商名称';
COMMENT ON COLUMN public.ai_providers.provider_type IS '服务商类型：api/local/proxy等';
COMMENT ON COLUMN public.ai_providers.config IS '服务商配置JSON，不建议存明文密钥';
COMMENT ON COLUMN public.ai_providers.status IS '状态：1启用，2禁用';
COMMENT ON COLUMN public.ai_providers.created_at IS '创建时间';
COMMENT ON COLUMN public.ai_providers.updated_at IS '更新时间';


-- public.files definition

-- Drop table

-- DROP TABLE public.files;

CREATE TABLE public.files
(
    id            bigserial                                      NOT NULL,
    user_id       int8                                           NULL,
    file_name     varchar(255)                                   NOT NULL,
    original_name varchar(255)                                   NULL,
    file_type     varchar(50)                                    NULL,
    mime_type     varchar(100)                                   NULL,
    file_ext      varchar(20)                                    NULL,
    file_size     int8                                           NULL,
    storage_type  varchar(50) DEFAULT 'local'::character varying NOT NULL,
    storage_path  text                                           NOT NULL,
    public_url    text                                           NULL,
    checksum      varchar(128)                                   NULL,
    metadata      jsonb       DEFAULT '{}'::jsonb                NOT NULL,
    status        int2        DEFAULT 1                          NOT NULL,
    created_at    timestamptz DEFAULT now()                      NOT NULL,
    CONSTRAINT ck_files_status CHECK ((status = ANY (ARRAY [0, 1, 2]))),
    CONSTRAINT files_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_files_created_at ON public.files USING btree (created_at DESC);
CREATE INDEX idx_files_user_id ON public.files USING btree (user_id);
COMMENT ON TABLE public.files IS '文件元信息表';

-- Column comments

COMMENT ON COLUMN public.files.id IS '文件ID';
COMMENT ON COLUMN public.files.user_id IS '上传或归属用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.files.file_name IS '系统文件名';
COMMENT ON COLUMN public.files.original_name IS '原始文件名';
COMMENT ON COLUMN public.files.file_type IS '文件类型：image/video/audio/document/other';
COMMENT ON COLUMN public.files.mime_type IS 'MIME类型';
COMMENT ON COLUMN public.files.file_ext IS '文件扩展名';
COMMENT ON COLUMN public.files.file_size IS '文件大小，单位字节';
COMMENT ON COLUMN public.files.storage_type IS '存储类型：local/s3/oss/cos/minio';
COMMENT ON COLUMN public.files.storage_path IS '存储路径';
COMMENT ON COLUMN public.files.public_url IS '公开访问地址';
COMMENT ON COLUMN public.files.checksum IS '文件校验值';
COMMENT ON COLUMN public.files.metadata IS '文件扩展信息JSON';
COMMENT ON COLUMN public.files.status IS '状态：0上传中，1正常，2删除';
COMMENT ON COLUMN public.files.created_at IS '创建时间';


-- public.generate_task_outputs definition

-- Drop table

-- DROP TABLE public.generate_task_outputs;

CREATE TABLE public.generate_task_outputs
(
    id          bigserial                       NOT NULL,
    task_id     int8                            NOT NULL,
    user_id     int8                            NOT NULL,
    output_type varchar(50)                     NOT NULL,
    file_id     int8                            NULL,
    "content"   text                            NULL,
    metadata    jsonb       DEFAULT '{}'::jsonb NOT NULL,
    sort_order  int4        DEFAULT 0           NOT NULL,
    created_at  timestamptz DEFAULT now()       NOT NULL,
    CONSTRAINT generate_task_outputs_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_generate_task_outputs_file_id ON public.generate_task_outputs USING btree (file_id);
CREATE INDEX idx_generate_task_outputs_task_id ON public.generate_task_outputs USING btree (task_id);
CREATE INDEX idx_generate_task_outputs_user_id ON public.generate_task_outputs USING btree (user_id);
COMMENT ON TABLE public.generate_task_outputs IS 'AIGC任务输出结果表';

-- Column comments

COMMENT ON COLUMN public.generate_task_outputs.id IS '结果ID';
COMMENT ON COLUMN public.generate_task_outputs.task_id IS '任务ID，逻辑关联 generate_tasks.id';
COMMENT ON COLUMN public.generate_task_outputs.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.generate_task_outputs.output_type IS '输出类型：text/image/video/audio/file';
COMMENT ON COLUMN public.generate_task_outputs.file_id IS '文件ID，逻辑关联 files.id';
COMMENT ON COLUMN public.generate_task_outputs."content" IS '文本类输出内容';
COMMENT ON COLUMN public.generate_task_outputs.metadata IS '输出结果扩展信息JSON';
COMMENT ON COLUMN public.generate_task_outputs.sort_order IS '结果排序';
COMMENT ON COLUMN public.generate_task_outputs.created_at IS '创建时间';


-- public.generate_tasks definition

-- Drop table

-- DROP TABLE public.generate_tasks;

CREATE TABLE public.generate_tasks
(
    id                       bigserial                                                 NOT NULL,
    task_no                  varchar(64)                                               NOT NULL,
    user_id                  int8                                                      NOT NULL,
    model_id                 int8                                                      NULL,
    task_type                varchar(50)                                               NOT NULL,
    status                   varchar(20) DEFAULT 'pending'::character varying          NOT NULL,
    progress                 int4        DEFAULT 0                                     NOT NULL,
    title                    varchar(200)                                              NULL,
    prompt                   text                                                      NULL,
    negative_prompt          text                                                      NULL,
    params                   jsonb       DEFAULT '{}'::jsonb                           NOT NULL,
    input_files              jsonb       DEFAULT '[]'::jsonb                           NOT NULL,
    result_summary           jsonb       DEFAULT '{}'::jsonb                           NOT NULL,
    cost_point               int8        DEFAULT 0                                     NOT NULL,
    provider_task_id         varchar(255)                                              NULL,
    error_code               varchar(100)                                              NULL,
    error_message            text                                                      NULL,
    submitted_at             timestamptz DEFAULT now()                                 NOT NULL,
    started_at               timestamptz                                               NULL,
    finished_at              timestamptz                                               NULL,
    created_at               timestamptz DEFAULT now()                                 NOT NULL,
    updated_at               timestamptz DEFAULT now()                                 NOT NULL,
    pricing_snapshot         jsonb       DEFAULT '{}'::jsonb                           NOT NULL,
    quoted_point             int8        DEFAULT 0                                     NOT NULL,
    idempotency_key          varchar(128)                                              NULL,
    request_hash             varchar(64)                                               NULL,
    dispatch_status          varchar(20) DEFAULT 'pending'::character varying          NOT NULL,
    dispatch_attempts        int4        DEFAULT 0                                     NOT NULL,
    last_dispatch_at         timestamptz                                               NULL,
    last_celery_task_id      varchar(64)                                               NULL,
    dispatch_error           text                                                      NULL,
    provider_request_key     varchar(128)                                              NULL,
    attempt_count            int4        DEFAULT 0                                     NOT NULL,
    max_attempts             int4        DEFAULT 3                                     NOT NULL,
    next_retry_at            timestamptz                                               NULL,
    lease_expires_at         timestamptz                                               NULL,
    last_heartbeat_at        timestamptz                                               NULL,
    worker_id                varchar(128)                                              NULL,
    execution_stage          varchar(32) DEFAULT 'provider_pending'::character varying NOT NULL,
    provider_result_snapshot jsonb       DEFAULT '{}'::jsonb                           NOT NULL,
    provider_succeeded_at    timestamptz                                               NULL,
    output_persisted_at      timestamptz                                               NULL,
    CONSTRAINT ck_gen_task_dispatch_attempts CHECK ((dispatch_attempts >= 0)),
    CONSTRAINT ck_gen_task_dispatch_status CHECK (((dispatch_status)::text = ANY
                                                   ((ARRAY ['pending'::character varying, 'published'::character varying, 'failed'::character varying])::text[]))),
    CONSTRAINT ck_generate_tasks_cost_point CHECK ((cost_point >= 0)),
    CONSTRAINT ck_generate_tasks_progress CHECK (((progress >= 0) AND (progress <= 100))),
    CONSTRAINT ck_generate_tasks_status CHECK (((status)::text = ANY
                                                ((ARRAY ['pending'::character varying, 'processing'::character varying, 'success'::character varying, 'failed'::character varying, 'cancelled'::character varying])::text[]))),
    CONSTRAINT generate_tasks_pkey PRIMARY KEY (id),
    CONSTRAINT uk_generate_tasks_task_no UNIQUE (task_no),
    CONSTRAINT uq_generate_task_user_idempotency_key UNIQUE (user_id, idempotency_key)
);
CREATE INDEX idx_gen_task_dispatch ON public.generate_tasks USING btree (status, dispatch_status, submitted_at);
CREATE INDEX idx_gen_task_lease ON public.generate_tasks USING btree (status, lease_expires_at);
CREATE INDEX idx_gen_task_retry ON public.generate_tasks USING btree (status, next_retry_at);
CREATE INDEX idx_gen_task_user_status ON public.generate_tasks USING btree (user_id, status);
CREATE INDEX idx_gen_task_user_submit ON public.generate_tasks USING btree (user_id, submitted_at);
CREATE INDEX idx_generate_tasks_model_id ON public.generate_tasks USING btree (model_id);
CREATE INDEX idx_generate_tasks_status ON public.generate_tasks USING btree (status);
CREATE INDEX idx_generate_tasks_submitted_at ON public.generate_tasks USING btree (submitted_at DESC);
CREATE INDEX idx_generate_tasks_task_type ON public.generate_tasks USING btree (task_type);
CREATE INDEX idx_generate_tasks_user_id ON public.generate_tasks USING btree (user_id);
CREATE INDEX idx_generate_tasks_user_status ON public.generate_tasks USING btree (user_id, status);
CREATE UNIQUE INDEX uq_generate_task_provider_request_key ON public.generate_tasks USING btree (provider_request_key) WHERE (provider_request_key IS NOT NULL);
COMMENT ON TABLE public.generate_tasks IS 'AIGC生成任务表';

-- Column comments

COMMENT ON COLUMN public.generate_tasks.id IS '任务ID';
COMMENT ON COLUMN public.generate_tasks.task_no IS '任务编号，对外展示或接口查询使用';
COMMENT ON COLUMN public.generate_tasks.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.generate_tasks.model_id IS '模型ID，逻辑关联 ai_models.id';
COMMENT ON COLUMN public.generate_tasks.task_type IS '任务类型：text_to_text/text_to_image/image_to_image/text_to_video/image_to_video/audio_to_text/text_to_audio等';
COMMENT ON COLUMN public.generate_tasks.status IS '任务状态：pending/processing/success/failed/cancelled';
COMMENT ON COLUMN public.generate_tasks.progress IS '任务进度，0到100';
COMMENT ON COLUMN public.generate_tasks.title IS '任务标题';
COMMENT ON COLUMN public.generate_tasks.prompt IS '正向提示词';
COMMENT ON COLUMN public.generate_tasks.negative_prompt IS '反向提示词';
COMMENT ON COLUMN public.generate_tasks.params IS '生成参数JSON';
COMMENT ON COLUMN public.generate_tasks.input_files IS '输入文件列表JSON';
COMMENT ON COLUMN public.generate_tasks.result_summary IS '结果摘要JSON';
COMMENT ON COLUMN public.generate_tasks.cost_point IS '任务完成后的最终结算积分';
COMMENT ON COLUMN public.generate_tasks.provider_task_id IS '第三方服务商任务ID';
COMMENT ON COLUMN public.generate_tasks.error_code IS '失败错误码';
COMMENT ON COLUMN public.generate_tasks.error_message IS '失败错误信息';
COMMENT ON COLUMN public.generate_tasks.submitted_at IS '任务提交时间';
COMMENT ON COLUMN public.generate_tasks.started_at IS '任务开始处理时间';
COMMENT ON COLUMN public.generate_tasks.finished_at IS '任务完成时间';
COMMENT ON COLUMN public.generate_tasks.created_at IS '创建时间';
COMMENT ON COLUMN public.generate_tasks.updated_at IS '更新时间';
COMMENT ON COLUMN public.generate_tasks.pricing_snapshot IS '任务创建时使用的定价规则与全局策略快照';
COMMENT ON COLUMN public.generate_tasks.quoted_point IS '任务提交时的报价及冻结积分';
COMMENT ON COLUMN public.generate_tasks.idempotency_key IS '客户端生成任务请求幂等键，同一用户内唯一';
COMMENT ON COLUMN public.generate_tasks.request_hash IS '生成任务请求内容的SHA-256摘要';


-- public.operation_logs definition

-- Drop table

-- DROP TABLE public.operation_logs;

CREATE TABLE public.operation_logs
(
    id             bigserial                                        NOT NULL,
    user_id        int8                                             NULL,
    username       varchar(100)                                     NULL,
    "action"       varchar(100)                                     NOT NULL,
    resource_type  varchar(100)                                     NULL,
    resource_id    varchar(100)                                     NULL,
    description    text                                             NULL,
    request_method varchar(20)                                      NULL,
    request_path   text                                             NULL,
    ip_address     varchar(64)                                      NULL,
    user_agent     text                                             NULL,
    status         varchar(20) DEFAULT 'success'::character varying NOT NULL,
    error_message  text                                             NULL,
    metadata       jsonb       DEFAULT '{}'::jsonb                  NOT NULL,
    created_at     timestamptz DEFAULT now()                        NOT NULL,
    CONSTRAINT operation_logs_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_operation_logs_action ON public.operation_logs USING btree (action);
CREATE INDEX idx_operation_logs_created_at ON public.operation_logs USING btree (created_at DESC);
CREATE INDEX idx_operation_logs_resource ON public.operation_logs USING btree (resource_type, resource_id);
CREATE INDEX idx_operation_logs_user_id ON public.operation_logs USING btree (user_id);
COMMENT ON TABLE public.operation_logs IS '后台操作日志和审计日志表';

-- Column comments

COMMENT ON COLUMN public.operation_logs.id IS '日志ID';
COMMENT ON COLUMN public.operation_logs.user_id IS '操作用户ID，逻辑关联 users.id，可为空';
COMMENT ON COLUMN public.operation_logs.username IS '操作时用户名快照';
COMMENT ON COLUMN public.operation_logs."action" IS '操作动作编码，如 login/create_task/delete_user';
COMMENT ON COLUMN public.operation_logs.resource_type IS '操作资源类型';
COMMENT ON COLUMN public.operation_logs.resource_id IS '操作资源ID';
COMMENT ON COLUMN public.operation_logs.description IS '操作描述';
COMMENT ON COLUMN public.operation_logs.request_method IS '请求方法';
COMMENT ON COLUMN public.operation_logs.request_path IS '请求路径';
COMMENT ON COLUMN public.operation_logs.ip_address IS '客户端IP';
COMMENT ON COLUMN public.operation_logs.user_agent IS '客户端User-Agent';
COMMENT ON COLUMN public.operation_logs.status IS '操作状态：success/failed';
COMMENT ON COLUMN public.operation_logs.error_message IS '失败错误信息';
COMMENT ON COLUMN public.operation_logs.metadata IS '日志扩展信息JSON';
COMMENT ON COLUMN public.operation_logs.created_at IS '创建时间';


-- public.orders definition

-- Drop table

-- DROP TABLE public.orders;

CREATE TABLE public.orders
(
    id               bigserial                                           NOT NULL,
    order_no         varchar(64)                                         NOT NULL,
    user_id          int8                                                NOT NULL,
    order_type       varchar(50)                                         NOT NULL,
    plan_id          int8                                                NULL,
    amount           numeric(12, 2) DEFAULT 0                            NOT NULL,
    currency         varchar(10)    DEFAULT 'CNY'::character varying     NOT NULL,
    status           varchar(20)    DEFAULT 'pending'::character varying NOT NULL,
    paid_at          timestamptz                                         NULL,
    cancelled_at     timestamptz                                         NULL,
    metadata         jsonb          DEFAULT '{}'::jsonb                  NOT NULL,
    created_at       timestamptz    DEFAULT now()                        NOT NULL,
    updated_at       timestamptz    DEFAULT now()                        NOT NULL,
    idempotency_key  varchar(128)                                        NULL,
    request_hash     varchar(64)                                         NULL,
    subject          varchar(200)                                        NOT NULL,
    grant_points     int8           DEFAULT 0                            NOT NULL,
    product_snapshot jsonb          DEFAULT '{}'::jsonb                  NOT NULL,
    expired_at       timestamptz                                         NULL,
    refunded_at      timestamptz                                         NULL,
    CONSTRAINT ck_order_amount_non_negative CHECK ((amount >= (0)::numeric)),
    CONSTRAINT ck_order_grant_points_non_negative CHECK ((grant_points >= 0)),
    CONSTRAINT orders_pkey PRIMARY KEY (id),
    CONSTRAINT uk_orders_order_no UNIQUE (order_no),
    CONSTRAINT uq_order_user_idempotency_key UNIQUE (user_id, idempotency_key)
);
CREATE INDEX idx_orders_created_at ON public.orders USING btree (created_at DESC);
CREATE INDEX idx_orders_status ON public.orders USING btree (status);
CREATE INDEX idx_orders_user_id ON public.orders USING btree (user_id);
COMMENT ON TABLE public.orders IS '订单表';

-- Column comments

COMMENT ON COLUMN public.orders.id IS '订单ID';
COMMENT ON COLUMN public.orders.order_no IS '订单编号，唯一';
COMMENT ON COLUMN public.orders.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.orders.order_type IS '订单类型：plan/points/custom';
COMMENT ON COLUMN public.orders.plan_id IS '套餐ID，逻辑关联 plans.id，可为空';
COMMENT ON COLUMN public.orders.amount IS '订单金额';
COMMENT ON COLUMN public.orders.currency IS '币种';
COMMENT ON COLUMN public.orders.status IS '订单状态：pending/paid/cancelled/refunded/closed';
COMMENT ON COLUMN public.orders.paid_at IS '支付完成时间';
COMMENT ON COLUMN public.orders.cancelled_at IS '取消时间';
COMMENT ON COLUMN public.orders.metadata IS '订单扩展信息JSON';
COMMENT ON COLUMN public.orders.created_at IS '创建时间';
COMMENT ON COLUMN public.orders.updated_at IS '更新时间';


-- public.payments definition

-- Drop table

-- DROP TABLE public.payments;

CREATE TABLE public.payments
(
    id                   bigserial                                        NOT NULL,
    payment_no           varchar(64)                                      NOT NULL,
    order_id             int8                                             NOT NULL,
    user_id              int8                                             NOT NULL,
    channel              varchar(50)                                      NOT NULL,
    amount               numeric(12, 2)                                   NOT NULL,
    currency             varchar(10) DEFAULT 'CNY'::character varying     NOT NULL,
    status               varchar(20) DEFAULT 'pending'::character varying NOT NULL,
    third_party_trade_no varchar(128)                                     NULL,
    paid_at              timestamptz                                      NULL,
    metadata             jsonb       DEFAULT '{}'::jsonb                  NOT NULL,
    created_at           timestamptz DEFAULT now()                        NOT NULL,
    updated_at           timestamptz DEFAULT now()                        NOT NULL,
    failure_code         varchar(100)                                     NULL,
    failure_message      text                                             NULL,
    notified_at          timestamptz                                      NULL,
    closed_at            timestamptz                                      NULL,
    refunded_at          timestamptz                                      NULL,
    CONSTRAINT ck_payment_amount_non_negative CHECK ((amount >= (0)::numeric)),
    CONSTRAINT payments_pkey PRIMARY KEY (id),
    CONSTRAINT uk_payments_payment_no UNIQUE (payment_no)
);
CREATE INDEX idx_payments_order_id ON public.payments USING btree (order_id);
CREATE INDEX idx_payments_status ON public.payments USING btree (status);
CREATE INDEX idx_payments_user_id ON public.payments USING btree (user_id);
CREATE UNIQUE INDEX uq_payment_channel_third_party_trade_no ON public.payments USING btree (channel, third_party_trade_no) WHERE (third_party_trade_no IS NOT NULL);
CREATE UNIQUE INDEX uq_payment_order_channel_active ON public.payments USING btree (order_id, channel) WHERE (
    (status)::text = ANY ((ARRAY ['pending'::character varying, 'processing'::character varying])::text[]));
CREATE UNIQUE INDEX uq_payment_order_success ON public.payments USING btree (order_id) WHERE ((status)::text = 'success'::text);
COMMENT ON TABLE public.payments IS '支付流水表';

-- Column comments

COMMENT ON COLUMN public.payments.id IS '支付ID';
COMMENT ON COLUMN public.payments.payment_no IS '支付流水编号，唯一';
COMMENT ON COLUMN public.payments.order_id IS '订单ID，逻辑关联 orders.id';
COMMENT ON COLUMN public.payments.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.payments.channel IS '支付渠道：wechat/alipay/stripe/manual等';
COMMENT ON COLUMN public.payments.amount IS '支付金额';
COMMENT ON COLUMN public.payments.currency IS '币种';
COMMENT ON COLUMN public.payments.status IS '支付状态：pending/success/failed/refunded/closed';
COMMENT ON COLUMN public.payments.third_party_trade_no IS '第三方支付平台交易号';
COMMENT ON COLUMN public.payments.paid_at IS '支付成功时间';
COMMENT ON COLUMN public.payments.metadata IS '支付扩展信息JSON';
COMMENT ON COLUMN public.payments.created_at IS '创建时间';
COMMENT ON COLUMN public.payments.updated_at IS '更新时间';


-- public."plans" definition

-- Drop table

-- DROP TABLE public."plans";

CREATE TABLE public."plans"
(
    id                   bigserial                                       NOT NULL,
    code                 varchar(50)                                     NOT NULL,
    "name"               varchar(100)                                    NOT NULL,
    description          text                                            NULL,
    monthly_points       int8           DEFAULT 0                        NOT NULL,
    price_amount         numeric(12, 2) DEFAULT 0                        NOT NULL,
    currency             varchar(10)    DEFAULT 'CNY'::character varying NOT NULL,
    max_concurrent_tasks int4           DEFAULT 1                        NOT NULL,
    max_tasks_per_day    int4                                            NULL,
    features             jsonb          DEFAULT '{}'::jsonb              NOT NULL,
    status               int2           DEFAULT 1                        NOT NULL,
    created_at           timestamptz    DEFAULT now()                    NOT NULL,
    updated_at           timestamptz    DEFAULT now()                    NOT NULL,
    CONSTRAINT plans_pkey PRIMARY KEY (id),
    CONSTRAINT uk_plans_code UNIQUE (code)
);
COMMENT ON TABLE public."plans" IS '套餐配置表';

-- Column comments

COMMENT ON COLUMN public."plans".id IS '套餐ID';
COMMENT ON COLUMN public."plans".code IS '套餐编码：free/plus/pro/team';
COMMENT ON COLUMN public."plans"."name" IS '套餐名称';
COMMENT ON COLUMN public."plans".description IS '套餐说明';
COMMENT ON COLUMN public."plans".monthly_points IS '每月赠送积分';
COMMENT ON COLUMN public."plans".price_amount IS '套餐价格';
COMMENT ON COLUMN public."plans".currency IS '币种';
COMMENT ON COLUMN public."plans".max_concurrent_tasks IS '最大并发生成任务数';
COMMENT ON COLUMN public."plans".max_tasks_per_day IS '每日最大任务数，NULL表示不限制';
COMMENT ON COLUMN public."plans".features IS '套餐功能配置JSON';
COMMENT ON COLUMN public."plans".status IS '状态：1启用，2禁用';
COMMENT ON COLUMN public."plans".created_at IS '创建时间';
COMMENT ON COLUMN public."plans".updated_at IS '更新时间';


-- public.point_transactions definition

-- Drop table

-- DROP TABLE public.point_transactions;

CREATE TABLE public.point_transactions
(
    id               bigserial                       NOT NULL,
    user_id          int8                            NOT NULL,
    transaction_no   varchar(64)                     NOT NULL,
    transaction_type varchar(50)                     NOT NULL,
    change_amount    int8                            NOT NULL,
    balance_after    int8                            NOT NULL,
    related_type     varchar(50)                     NULL,
    related_id       int8                            NULL,
    description      text                            NULL,
    metadata         jsonb       DEFAULT '{}'::jsonb NOT NULL,
    created_at       timestamptz DEFAULT now()       NOT NULL,
    CONSTRAINT point_transactions_pkey PRIMARY KEY (id),
    CONSTRAINT uk_point_transactions_no UNIQUE (transaction_no)
);
CREATE INDEX idx_point_transactions_created_at ON public.point_transactions USING btree (created_at DESC);
CREATE INDEX idx_point_transactions_related ON public.point_transactions USING btree (related_type, related_id);
CREATE INDEX idx_point_transactions_user_id ON public.point_transactions USING btree (user_id);
CREATE UNIQUE INDEX uq_point_transaction_related_business ON public.point_transactions USING btree (user_id, transaction_type, related_type, related_id) WHERE (related_id IS NOT NULL);
COMMENT ON TABLE public.point_transactions IS '积分变动流水表';

-- Column comments

COMMENT ON COLUMN public.point_transactions.id IS '流水ID';
COMMENT ON COLUMN public.point_transactions.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.point_transactions.transaction_no IS '积分流水编号，唯一';
COMMENT ON COLUMN public.point_transactions.transaction_type IS '流水类型：recharge/task_cost/task_refund/admin_adjust/monthly_grant/gift';
COMMENT ON COLUMN public.point_transactions.change_amount IS '积分变化值，增加为正数，扣减为负数';
COMMENT ON COLUMN public.point_transactions.balance_after IS '变动后的积分余额';
COMMENT ON COLUMN public.point_transactions.related_type IS '关联业务类型：generate_task/order/admin等';
COMMENT ON COLUMN public.point_transactions.related_id IS '关联业务ID';
COMMENT ON COLUMN public.point_transactions.description IS '流水说明';
COMMENT ON COLUMN public.point_transactions.metadata IS '流水扩展信息JSON';
COMMENT ON COLUMN public.point_transactions.created_at IS '创建时间';


-- public.system_configs definition

-- Drop table

-- DROP TABLE public.system_configs;

CREATE TABLE public.system_configs
(
    id           bigserial                       NOT NULL,
    config_key   varchar(100)                    NOT NULL,
    config_value jsonb       DEFAULT '{}'::jsonb NOT NULL,
    description  text                            NULL,
    is_public    bool        DEFAULT false       NOT NULL,
    status       int2        DEFAULT 1           NOT NULL,
    created_at   timestamptz DEFAULT now()       NOT NULL,
    updated_at   timestamptz DEFAULT now()       NOT NULL,
    CONSTRAINT system_configs_pkey PRIMARY KEY (id),
    CONSTRAINT uk_system_configs_key UNIQUE (config_key)
);
COMMENT ON TABLE public.system_configs IS '系统配置表';

-- Column comments

COMMENT ON COLUMN public.system_configs.id IS '配置ID';
COMMENT ON COLUMN public.system_configs.config_key IS '配置键';
COMMENT ON COLUMN public.system_configs.config_value IS '配置值JSON';
COMMENT ON COLUMN public.system_configs.description IS '配置说明';
COMMENT ON COLUMN public.system_configs.is_public IS '是否允许前端公开读取';
COMMENT ON COLUMN public.system_configs.status IS '状态：1启用，2禁用';
COMMENT ON COLUMN public.system_configs.created_at IS '创建时间';
COMMENT ON COLUMN public.system_configs.updated_at IS '更新时间';


-- public.user_assets definition

-- Drop table

-- DROP TABLE public.user_assets;

CREATE TABLE public.user_assets
(
    id          bigserial                                        NOT NULL,
    user_id     int8                                             NOT NULL,
    task_id     int8                                             NULL,
    file_id     int8                                             NULL,
    asset_type  varchar(50)                                      NOT NULL,
    title       varchar(200)                                     NULL,
    description text                                             NULL,
    visibility  varchar(20) DEFAULT 'private'::character varying NOT NULL,
    metadata    jsonb       DEFAULT '{}'::jsonb                  NOT NULL,
    status      int2        DEFAULT 1                            NOT NULL,
    created_at  timestamptz DEFAULT now()                        NOT NULL,
    updated_at  timestamptz DEFAULT now()                        NOT NULL,
    output_id   int8                                             NULL,
    CONSTRAINT user_assets_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_user_assets_created_at ON public.user_assets USING btree (created_at DESC);
CREATE INDEX idx_user_assets_file_id ON public.user_assets USING btree (file_id);
CREATE INDEX idx_user_assets_task_id ON public.user_assets USING btree (task_id);
CREATE INDEX idx_user_assets_user_id ON public.user_assets USING btree (user_id);
CREATE UNIQUE INDEX uk_user_assets_output_id ON public.user_assets USING btree (output_id) WHERE (output_id IS NOT NULL);
COMMENT ON TABLE public.user_assets IS '用户作品或资产表';

-- Column comments

COMMENT ON COLUMN public.user_assets.id IS '资产ID';
COMMENT ON COLUMN public.user_assets.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.user_assets.task_id IS '来源任务ID，逻辑关联 generate_tasks.id';
COMMENT ON COLUMN public.user_assets.file_id IS '文件ID，逻辑关联 files.id';
COMMENT ON COLUMN public.user_assets.asset_type IS '资产类型：image/video/audio/text/document';
COMMENT ON COLUMN public.user_assets.title IS '资产标题';
COMMENT ON COLUMN public.user_assets.description IS '资产描述';
COMMENT ON COLUMN public.user_assets.visibility IS '可见性：private/public/team';
COMMENT ON COLUMN public.user_assets.metadata IS '资产扩展信息JSON';
COMMENT ON COLUMN public.user_assets.status IS '状态：1正常，2删除';
COMMENT ON COLUMN public.user_assets.created_at IS '创建时间';
COMMENT ON COLUMN public.user_assets.updated_at IS '更新时间';
COMMENT ON COLUMN public.user_assets.output_id IS '来源生成结果ID，逻辑关联 generate_task_outputs.id';


-- public.user_point_accounts definition

-- Drop table

-- DROP TABLE public.user_point_accounts;

CREATE TABLE public.user_point_accounts
(
    id             bigserial                 NOT NULL,
    user_id        int8                      NOT NULL,
    balance        int8        DEFAULT 0     NOT NULL,
    frozen_balance int8        DEFAULT 0     NOT NULL,
    created_at     timestamptz DEFAULT now() NOT NULL,
    updated_at     timestamptz DEFAULT now() NOT NULL,
    CONSTRAINT ck_point_accounts_balance CHECK ((balance >= 0)),
    CONSTRAINT ck_point_accounts_frozen_balance CHECK ((frozen_balance >= 0)),
    CONSTRAINT uk_user_point_accounts_user_id UNIQUE (user_id),
    CONSTRAINT user_point_accounts_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE public.user_point_accounts IS '用户积分账户表';

-- Column comments

COMMENT ON COLUMN public.user_point_accounts.id IS '积分账户ID';
COMMENT ON COLUMN public.user_point_accounts.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.user_point_accounts.balance IS '可用积分余额';
COMMENT ON COLUMN public.user_point_accounts.frozen_balance IS '冻结积分余额';
COMMENT ON COLUMN public.user_point_accounts.created_at IS '创建时间';
COMMENT ON COLUMN public.user_point_accounts.updated_at IS '更新时间';


-- public.user_profiles definition

-- Drop table

-- DROP TABLE public.user_profiles;

CREATE TABLE public.user_profiles
(
    id         bigserial                       NOT NULL,
    user_id    int8                            NOT NULL,
    phone      varchar(30)                     NULL,
    email      varchar(100)                    NULL,
    company    varchar(100)                    NULL,
    bio        text                            NULL,
    metadata   jsonb       DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamptz DEFAULT now()       NOT NULL,
    updated_at timestamptz DEFAULT now()       NOT NULL,
    CONSTRAINT uk_user_profiles_user_id UNIQUE (user_id),
    CONSTRAINT user_profiles_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_user_profiles_user_id ON public.user_profiles USING btree (user_id);
COMMENT ON TABLE public.user_profiles IS '用户扩展资料表';

-- Column comments

COMMENT ON COLUMN public.user_profiles.id IS '资料ID';
COMMENT ON COLUMN public.user_profiles.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.user_profiles.phone IS '手机号';
COMMENT ON COLUMN public.user_profiles.email IS '邮箱';
COMMENT ON COLUMN public.user_profiles.company IS '公司或组织名称';
COMMENT ON COLUMN public.user_profiles.bio IS '用户简介';
COMMENT ON COLUMN public.user_profiles.metadata IS '扩展资料JSON';
COMMENT ON COLUMN public.user_profiles.created_at IS '创建时间';
COMMENT ON COLUMN public.user_profiles.updated_at IS '更新时间';


-- public.user_subscriptions definition

-- Drop table

-- DROP TABLE public.user_subscriptions;

CREATE TABLE public.user_subscriptions
(
    id         bigserial                                       NOT NULL,
    user_id    int8                                            NOT NULL,
    plan_id    int8                                            NOT NULL,
    status     varchar(20) DEFAULT 'active'::character varying NOT NULL,
    started_at timestamptz DEFAULT now()                       NOT NULL,
    expired_at timestamptz                                     NULL,
    metadata   jsonb       DEFAULT '{}'::jsonb                 NOT NULL,
    created_at timestamptz DEFAULT now()                       NOT NULL,
    updated_at timestamptz DEFAULT now()                       NOT NULL,
    CONSTRAINT user_subscriptions_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_user_subscriptions_plan_id ON public.user_subscriptions USING btree (plan_id);
CREATE INDEX idx_user_subscriptions_status ON public.user_subscriptions USING btree (status);
CREATE INDEX idx_user_subscriptions_user_id ON public.user_subscriptions USING btree (user_id);
COMMENT ON TABLE public.user_subscriptions IS '用户套餐订阅表';

-- Column comments

COMMENT ON COLUMN public.user_subscriptions.id IS '订阅ID';
COMMENT ON COLUMN public.user_subscriptions.user_id IS '用户ID，逻辑关联 users.id';
COMMENT ON COLUMN public.user_subscriptions.plan_id IS '套餐ID，逻辑关联 plans.id';
COMMENT ON COLUMN public.user_subscriptions.status IS '订阅状态：active/expired/cancelled/paused';
COMMENT ON COLUMN public.user_subscriptions.started_at IS '订阅开始时间';
COMMENT ON COLUMN public.user_subscriptions.expired_at IS '订阅过期时间';
COMMENT ON COLUMN public.user_subscriptions.metadata IS '订阅扩展信息JSON';
COMMENT ON COLUMN public.user_subscriptions.created_at IS '创建时间';
COMMENT ON COLUMN public.user_subscriptions.updated_at IS '更新时间';


-- public.users definition

-- Drop table

-- DROP TABLE public.users;

CREATE TABLE public.users
(
    id            bigserial                                     NOT NULL,
    account       varchar(100)                                  NOT NULL,
    password_hash varchar(255)                                  NOT NULL,
    username      varchar(50)                                   NULL,
    avatar_url    text                                          NULL,
    "role"        varchar(20) DEFAULT 'user'::character varying NOT NULL,
    status        int2        DEFAULT 1                         NOT NULL,
    last_login_at timestamptz                                   NULL,
    created_at    timestamptz DEFAULT now()                     NOT NULL,
    updated_at    timestamptz DEFAULT now()                     NOT NULL,
    CONSTRAINT uk_users_account UNIQUE (account),
    CONSTRAINT users_pkey PRIMARY KEY (id)
);
CREATE INDEX idx_users_status ON public.users USING btree (status);
CREATE UNIQUE INDEX uq_users_account ON public.users USING btree (account);
COMMENT ON TABLE public.users IS '用户基础账号表';

-- Column comments

COMMENT ON COLUMN public.users.id IS '用户ID';
COMMENT ON COLUMN public.users.account IS '登录账号，唯一';
COMMENT ON COLUMN public.users.password_hash IS '密码哈希';
COMMENT ON COLUMN public.users.username IS '用户昵称';
COMMENT ON COLUMN public.users.avatar_url IS '用户头像地址';
COMMENT ON COLUMN public.users."role" IS '系统角色：admin/user/operator，不表示套餐';
COMMENT ON COLUMN public.users.status IS '用户状态：1正常，2禁用，3删除';
COMMENT ON COLUMN public.users.last_login_at IS '最后登录时间';
COMMENT ON COLUMN public.users.created_at IS '创建时间';
COMMENT ON COLUMN public.users.updated_at IS '更新时间';


-- public.auth_sessions definition

-- Drop table

-- DROP TABLE public.auth_sessions;

CREATE TABLE public.auth_sessions
(
    id                          uuid                                       NOT NULL,
    user_id                     int8                                       NOT NULL,
    refresh_token_hash          varchar(64)                                NOT NULL,
    previous_refresh_token_hash varchar(64)                                NULL,
    "version"                   int4         DEFAULT 1                     NOT NULL,
    user_agent                  varchar(255) DEFAULT ''::character varying NOT NULL,
    ip_address                  inet                                       NULL,
    expires_at                  timestamptz                                NOT NULL,
    last_seen_at                timestamptz                                NOT NULL,
    rotated_at                  timestamptz                                NULL,
    mfa_verified_at             timestamptz                                NULL,
    revoked_at                  timestamptz                                NULL,
    revoke_reason               varchar(64)  DEFAULT ''::character varying NOT NULL,
    created_at                  timestamptz  DEFAULT CURRENT_TIMESTAMP     NOT NULL,
    updated_at                  timestamptz  DEFAULT CURRENT_TIMESTAMP     NOT NULL,
    CONSTRAINT auth_sessions_pkey PRIMARY KEY (id),
    CONSTRAINT auth_sessions_version_check CHECK ((version > 0)),
    CONSTRAINT auth_sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users (id) ON DELETE CASCADE
);
CREATE INDEX idx_auth_session_expires ON public.auth_sessions USING btree (expires_at);
CREATE INDEX idx_auth_session_user_active ON public.auth_sessions USING btree (user_id, revoked_at);


-- public.canvas_workflows definition

-- Drop table

-- DROP TABLE public.canvas_workflows;

CREATE TABLE public.canvas_workflows
(
    id             bigserial                                      NOT NULL,
    workflow_no    varchar(64)                                    NOT NULL,
    user_id        int8                                           NOT NULL,
    title          varchar(200)                                   NOT NULL,
    description    text                                           NULL,
    schema_version int4        DEFAULT 1                          NOT NULL,
    nodes          jsonb       DEFAULT '[]'::jsonb                NOT NULL,
    edges          jsonb       DEFAULT '[]'::jsonb                NOT NULL,
    viewport       jsonb       DEFAULT '{}'::jsonb                NOT NULL,
    metadata       jsonb       DEFAULT '{}'::jsonb                NOT NULL,
    cover_url      text                                           NULL,
    node_count     int4        DEFAULT 0                          NOT NULL,
    edge_count     int4        DEFAULT 0                          NOT NULL,
    status         varchar(20) DEFAULT 'draft'::character varying NOT NULL,
    revision       int8        DEFAULT 1                          NOT NULL,
    last_opened_at timestamptz                                    NULL,
    created_at     timestamptz DEFAULT CURRENT_TIMESTAMP          NOT NULL,
    updated_at     timestamptz DEFAULT CURRENT_TIMESTAMP          NOT NULL,
    CONSTRAINT canvas_workflows_pkey PRIMARY KEY (id),
    CONSTRAINT ck_canvas_workflow_edge_count CHECK ((edge_count >= 0)),
    CONSTRAINT ck_canvas_workflow_edges_array CHECK ((jsonb_typeof(edges) = 'array'::text)),
    CONSTRAINT ck_canvas_workflow_metadata_object CHECK ((jsonb_typeof(metadata) = 'object'::text)),
    CONSTRAINT ck_canvas_workflow_node_count CHECK ((node_count >= 0)),
    CONSTRAINT ck_canvas_workflow_nodes_array CHECK ((jsonb_typeof(nodes) = 'array'::text)),
    CONSTRAINT ck_canvas_workflow_revision CHECK ((revision >= 1)),
    CONSTRAINT ck_canvas_workflow_schema_version CHECK ((schema_version >= 1)),
    CONSTRAINT ck_canvas_workflow_status CHECK (((status)::text = ANY
                                                 ((ARRAY ['draft'::character varying, 'published'::character varying, 'archived'::character varying, 'deleted'::character varying])::text[]))),
    CONSTRAINT ck_canvas_workflow_viewport_object CHECK ((jsonb_typeof(viewport) = 'object'::text)),
    CONSTRAINT uq_canvas_workflow_no UNIQUE (workflow_no),
    CONSTRAINT fk_canvas_workflow_user FOREIGN KEY (user_id) REFERENCES public.users (id) ON DELETE CASCADE
);
CREATE INDEX idx_canvas_wf_user_last_open ON public.canvas_workflows USING btree (user_id, last_opened_at);
CREATE INDEX idx_canvas_wf_user_status_update ON public.canvas_workflows USING btree (user_id, status, updated_at);


-- public.generation_outbox definition

-- Drop table

-- DROP TABLE public.generation_outbox;

CREATE TABLE public.generation_outbox
(
    id               bigserial                                                      NOT NULL,
    event_key        varchar(160)                                                   NOT NULL,
    task_id          int8                                                           NOT NULL,
    event_type       varchar(64) DEFAULT 'generation.task.ready'::character varying NOT NULL,
    payload          jsonb       DEFAULT '{}'::jsonb                                NOT NULL,
    status           varchar(20) DEFAULT 'pending'::character varying               NOT NULL,
    publish_attempts int4        DEFAULT 0                                          NOT NULL,
    available_at     timestamptz DEFAULT CURRENT_TIMESTAMP                          NOT NULL,
    published_at     timestamptz                                                    NULL,
    last_error       text                                                           NULL,
    created_at       timestamptz DEFAULT CURRENT_TIMESTAMP                          NOT NULL,
    updated_at       timestamptz DEFAULT CURRENT_TIMESTAMP                          NOT NULL,
    CONSTRAINT generation_outbox_event_key_key UNIQUE (event_key),
    CONSTRAINT generation_outbox_pkey PRIMARY KEY (id),
    CONSTRAINT generation_outbox_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.generate_tasks (id) ON DELETE CASCADE
);
CREATE INDEX idx_gen_outbox_ready ON public.generation_outbox USING btree (status, available_at);
CREATE INDEX idx_gen_outbox_task ON public.generation_outbox USING btree (task_id, created_at);