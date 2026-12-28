# 4. 数据表详细设计

根据隔离 PostgreSQL 16 目录实读。类型缩写 `timestamptz` 使用带时区时间，`exact_amount` 是约束在 [0, +∞) 且拒绝 NaN 的无定标 numeric 域。每张表下列出所有主键、唯一约束、外键、检查与额外索引。主键和唯一约束自带 B-tree，部分唯一索引在附加索引中。未声明的约束或索引即无。未写 ON DELETE / UPDATE 时数据库行为为 NO ACTION，Django 删除收集器的策略另由 ORM 定义。

“—”表示无数据库默认值。标注 ORM 的值只由 Django 提供。IDENTITY 与生成列表明由数据库生成。字段列中的 NULL 为“是”表示目录允许空值，仍须满足行级条件。月子表继承对应逻辑表定义。已有表位于 `hidata_common`，新增位于 `hs_mm`。

[按模块检索](TABLES.md) · [关系图](ER.md) · [总方案](README.md)

## 身份与权限

### users

**用户及管理员** · `hidata_common` · 沿用。保存唯一登录名、密码摘要、角色和停用状态。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|用户内部编号|
|`account`|`varchar(100)`|否|—|唯一登录账号，邮箱注册时保存已验证邮箱|
|`password_hash`|`varchar(255)`|否|—|登录密码的单向哈希|
|`username`|`varchar(50)`|是|—|前台展示昵称|
|`avatar_url`|`text`|是|—|头像地址|
|`role`|`varchar(20)`|否|ORM `'user'`|现有账号角色，管理员还须满足后台白名单|
|`status`|`smallint`|否|ORM `1`|账号状态，1 表示启用|
|`last_login_at`|`timestamptz`|是|—|最近成功登录时间|
|`last_login_ip`|`inet`|是|—|最近成功登录的来源 IP|
|`created_at`|`timestamptz`|否|ORM `创建时间`|注册时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|账号最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (account)`
- **索引** `CREATE INDEX users_account_63d03cf9_like ON users USING btree (account varchar_pattern_ops)`

### user_profiles

**用户资料** · `hidata_common` · 沿用。分离可编辑联系资料与登录身份。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|资料编号|
|`user_id`|`bigint`|否|—|资料所属用户，每人一份|
|`phone`|`varchar(30)`|是|—|可编辑联系手机号|
|`email`|`varchar(100)`|是|—|可编辑联系邮箱，修改不影响登录账号|
|`company`|`varchar(100)`|是|—|公司名称|
|`bio`|`text`|是|—|个人简介|
|`metadata`|`jsonb`|否|ORM `dict()`|其他资料和业务扩展信息|
|`created_at`|`timestamptz`|否|ORM `创建时间`|建档时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|资料最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (user_id)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`

### phone_identities

**手机身份** · `hidata_common` · 沿用。记录已验证的手机号与凭据初始化。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`phone`|`varchar(11)`|否|—|已验证的登录手机号|
|`user_id`|`bigint`|否|—|绑定账号，每人至多一个已验证号码|
|`credentials_initialized`|`boolean`|否|ORM `False`|是否已初始化该账号的登录凭据|
|`verified_at`|`timestamptz`|否|ORM `创建时间`|手机身份验证绑定时间|

- **主键** `PRIMARY KEY (phone)`
- **唯一** `UNIQUE (user_id)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX phone_identities_phone_aaa48742_like ON phone_identities USING btree (phone varchar_pattern_ops)`

### auth_sessions

**登录会话** · `hidata_common` · 沿用。设备级会话轮换、撤销与认证时间。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|登录会话标识，写入访问令牌|
|`user_id`|`bigint`|否|—|所属用户|
|`refresh_token_hash`|`varchar(64)`|否|—|当前刷新令牌密文段的单向摘要|
|`previous_refresh_token_hash`|`varchar(64)`|是|—|前一代刷新令牌摘要，用于并发轮换和重放识别|
|`version`|`integer`|否|ORM `1`|校验访问令牌的会话版本|
|`user_agent`|`varchar(255)`|否|ORM `''`|浏览器或设备提供的客户端标识|
|`ip_address`|`inet`|是|—|记录的客户端 IP|
|`expires_at`|`timestamptz`|否|—|会话失效时间|
|`last_seen_at`|`timestamptz`|否|—|最近一次会话活动时间|
|`rotated_at`|`timestamptz`|是|—|最近一次刷新令牌轮换时间|
|`mfa_verified_at`|`timestamptz`|是|—|最近通过多因素验证的时间|
|`revoked_at`|`timestamptz`|是|—|会话撤销时间|
|`revoke_reason`|`varchar(64)`|否|ORM `''`|撤销原因代码|
|`created_at`|`timestamptz`|否|ORM `创建时间`|会话创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|会话最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((version >= 0))`
- **索引** `CREATE INDEX auth_sessions_user_id_0d95a12e ON auth_sessions USING btree (user_id)`
- **索引** `CREATE INDEX idx_auth_session_expires ON auth_sessions USING btree (expires_at)`
- **索引** `CREATE INDEX idx_auth_session_user_active ON auth_sessions USING btree (user_id, revoked_at)`

### login_guards

**登录保护** · `hidata_common` · 沿用。按不可逆主体键累计失败和冷却。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`key`|`varchar(80)`|否|—|校验场景与主体 SHA-256 摘要组成的键|
|`failures`|`integer`|否|ORM `0`|该主体连续校验失败次数|
|`cooldown_until`|`timestamptz`|是|—|短期禁止登录的截止时间|
|`locked`|`boolean`|否|ORM `False`|是否已锁定，锁定后需管理员解锁|

- **主键** `PRIMARY KEY (key)`
- **检查** `CHECK ((failures >= 0))`
- **索引** `CREATE INDEX login_guards_key_2849d66c_like ON login_guards USING btree (key varchar_pattern_ops)`

### roles

**角色目录** · `hs_mm` · P0。区分站点角色和应用角色。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`code`|`varchar(20)`|否|—|继承站点角色编码或应用内角色名|
|`scope`|`text`|否|—|权限作用域|
|`title`|`text`|否|—|显示名称|

- **主键** `PRIMARY KEY (code)`
- **唯一** `UNIQUE (code, scope)`
- **检查** `CHECK ((scope = ANY (ARRAY['site'::text, 'app'::text])))`

### admin_permissions

**权限点** · `hidata_common` · 沿用。统一管理功能授权编码。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|权限点编号|
|`code`|`varchar(100)`|否|—|后台权限点唯一代码|
|`name`|`varchar(100)`|否|—|权限点名称|
|`description`|`text`|是|—|权限范围说明|
|`created_at`|`timestamptz`|否|ORM `创建时间`|权限点创建时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (code)`
- **索引** `CREATE INDEX admin_permissions_code_af1524a6_like ON admin_permissions USING btree (code varchar_pattern_ops)`

### role_permissions

**角色授权** · `hs_mm` · P0。将角色展开为权限点集合。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`role_code`|`varchar(20)`|否|—|授权角色|
|`permission_id`|`bigint`|否|—|复用权限点主键|

- **主键** `PRIMARY KEY (role_code, permission_id)`
- **外键** `FOREIGN KEY (permission_id) REFERENCES admin_permissions(id)` · `FOREIGN KEY (role_code) REFERENCES roles(code)`

### open_applications

**客户应用** · `hidata_common` · 沿用。限定 Key、任务与文件的访问边界。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|开发者应用标识|
|`owner_id`|`bigint`|否|—|应用所有者，现有调用扣其账户积分|
|`name`|`varchar(100)`|否|—|控制台中的应用名称|
|`created_at`|`timestamptz`|否|ORM `创建时间`|应用创建时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (owner_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX open_applications_owner_id_aa40c60a ON open_applications USING btree (owner_id)`

### application_members

**应用成员** · `hs_mm` · P0。为团队协作预留应用内角色，不转移钱包。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`application_id`|`uuid`|否|—|归属应用|
|`user_id`|`bigint`|否|—|协作者账号|
|`role_code`|`varchar(20)`|否|—|应用角色|
|`scope`|`text`|是|生成 `'app'::text`|防止绑定站点管理角色|
|`joined_at`|`timestamptz`|否|`now()`|加入时间|

- **主键** `PRIMARY KEY (application_id, user_id)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id)` · `FOREIGN KEY (role_code, scope) REFERENCES roles(code, scope)` · `FOREIGN KEY (user_id) REFERENCES users(id)`
- **索引** `CREATE INDEX member_user ON application_members USING btree (user_id, application_id)`

## 凭据与额度

### open_api_key_budgets

**密钥家族预算** · `hidata_common` · 沿用。轮换后继续共享累计人民币上限。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|密钥族标识，轮换时沿用|
|`application_id`|`uuid`|否|—|该预算归属的应用|
|`spend_limit_cny`|`numeric(18,2)`|是|—|密钥族累计消费上限，单位人民币元，空值表示未设金额上限|
|`created_at`|`timestamptz`|否|ORM `创建时间`|预算建立时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX open_api_key_budgets_application_id_916fc2bc ON open_api_key_budgets USING btree (application_id)`

### open_api_keys

**应用密钥** · `hidata_common` · 沿用。保存前缀和认证摘要，停用旧钥。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|单次签发的密钥记录标识|
|`application_id`|`uuid`|否|—|该密钥归属的应用|
|`name`|`varchar(100)`|否|—|用户设置的密钥名称|
|`prefix`|`varchar(24)`|否|—|控制台展示的密钥前缀|
|`digest`|`varchar(64)`|否|—|完整随机密钥的 SHA-256 十六进制摘要，用于查找鉴权|
|`active`|`boolean`|否|ORM `True`|当前是否允许认证，轮换后旧密钥停用|
|`created_at`|`timestamptz`|否|ORM `创建时间`|密钥签发时间|
|`last_used_at`|`timestamptz`|是|—|最近使用时间，现有逻辑按 60 秒合并写入|
|`budget_id`|`uuid`|是|—|跨轮换共享的预算及权限族，历史记录可为空|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (digest)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (budget_id) REFERENCES open_api_key_budgets(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX open_api_keys_application_id_ecb6afcd ON open_api_keys USING btree (application_id)`
- **索引** `CREATE INDEX open_api_keys_budget_id_708cec59 ON open_api_keys USING btree (budget_id)`
- **索引** `CREATE INDEX open_api_keys_digest_120674dc_like ON open_api_keys USING btree (digest varchar_pattern_ops)`

### key_validity

**密钥有效期** · `hs_mm` · P0。按具体 Key 绝对过期。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`key_id`|`uuid`|否|—|单个密钥，不随轮换继承|
|`expires_at`|`timestamptz`|否|—|绝对失效时间|
|`created_at`|`timestamptz`|否|`now()`|设置时间|

- **主键** `PRIMARY KEY (key_id)`
- **外键** `FOREIGN KEY (key_id) REFERENCES open_api_keys(id)`
- **检查** `CHECK (((expires_at > created_at) AND isfinite(expires_at)))`

### key_policies

**家族访问策略** · `hs_mm` · P0。限制读写、网络、模型与并发和日额度。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`budget_id`|`uuid`|否|—|密钥家族，换钥不重置|
|`revision`|`bigint`|否|—|变更时递增|
|`mode`|`text`|否|—|只读或允许调用|
|`restrict_models`|`boolean`|否|`true`|启用时空白名单拒绝所有模型|
|`restrict_ip`|`boolean`|否|`true`|启用时空网段集拒绝访问|
|`rpm`|`integer`|是|—|每分钟最多新受理数|
|`concurrent_limit`|`integer`|是|—|同时在途数|
|`daily_limit`|`bigint`|是|—|UTC 自然日新受理笔数|
|`updated_at`|`timestamptz`|否|`now()`|策略版本写入时间|

- **主键** `PRIMARY KEY (budget_id)`
- **外键** `FOREIGN KEY (budget_id) REFERENCES open_api_key_budgets(id)`
- **检查** `CHECK ((concurrent_limit > 0))` · `CHECK ((daily_limit >= 0))` · `CHECK ((mode = ANY (ARRAY['read'::text, 'invoke'::text])))` · `CHECK ((revision > 0))` · `CHECK ((rpm > 0))`

### key_networks

**允许网段** · `hs_mm` · P0。匹配 IPv4 和 IPv6 客户端地址。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`budget_id`|`uuid`|否|—|策略家族|
|`network`|`cidr`|否|—|IPv4 或 IPv6 可信来源网段|

- **主键** `PRIMARY KEY (budget_id, network)`
- **外键** `FOREIGN KEY (budget_id) REFERENCES key_policies(budget_id)`

### key_models

**允许模型** · `hs_mm` · P0。以发布主键限制调用范围。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`budget_id`|`uuid`|否|—|策略家族|
|`publication_id`|`bigint`|否|—|规范模型，不以别名授权|

- **主键** `PRIMARY KEY (budget_id, publication_id)`
- **外键** `FOREIGN KEY (budget_id) REFERENCES key_policies(budget_id)` · `FOREIGN KEY (publication_id) REFERENCES open_model_publications(id)`

## 模型与路由

### ai_providers

**供应商** · `hidata_common` · 沿用。保留现有供应商主体与启停状态。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|供应商内部编号|
|`code`|`varchar(50)`|否|—|适配器识别的唯一供应商代码|
|`name`|`varchar(100)`|否|—|供应商名称|
|`provider_type`|`varchar(50)`|是|—|供应商分类|
|`config`|`jsonb`|否|ORM `dict()`|供应商扩展配置，新增配置不得含明文凭据|
|`status`|`smallint`|否|ORM `1`|供应商可用状态|
|`created_at`|`timestamptz`|否|ORM `创建时间`|供应商登记时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|配置最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (code)`
- **索引** `CREATE INDEX ai_providers_code_5502f8c0_like ON ai_providers USING btree (code varchar_pattern_ops)`

### ai_models

**内部模型** · `hidata_common` · 沿用。复用旧适配器的默认模型和参数。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|内部模型编号|
|`provider_id`|`bigint`|是|—|当前关联的供应商，可为空|
|`code`|`varchar(100)`|否|—|全局唯一内部模型代码|
|`name`|`varchar(100)`|否|—|内部模型名称|
|`model_type`|`varchar(50)`|否|—|现有模型分类|
|`input_types`|`jsonb`|否|ORM `list()`|可接受输入类型列表，现有文件校验会读取|
|`output_types`|`jsonb`|否|ORM `list()`|可产生输出类型列表|
|`default_params`|`jsonb`|否|ORM `dict()`|内部模型默认参数|
|`pricing_config`|`jsonb`|否|ORM `dict()`|现有报价和结算规则配置|
|`status`|`smallint`|否|ORM `1`|内部模型可用状态|
|`created_at`|`timestamptz`|否|ORM `创建时间`|模型登记时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|模型最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (code)`
- **外键** `FOREIGN KEY (provider_id) REFERENCES ai_providers(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX ai_models_code_c02d5da1_like ON ai_models USING btree (code varchar_pattern_ops)`
- **索引** `CREATE INDEX ai_models_provider_id_004616b7 ON ai_models USING btree (provider_id)`

### open_image_connections

**图像连接** · `hidata_common` · 沿用。兼容原版图像连接与加密凭据。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|图片连接版本标识|
|`label`|`varchar(120)`|否|—|管理员识别连接的名称|
|`protocol`|`varchar(32)`|否|—|图片适配协议标识|
|`base_url`|`varchar(1024)`|否|—|上游服务基础地址|
|`upstream_model`|`varchar(180)`|否|—|上游模型标识|
|`secret_ref`|`varchar(128)`|否|ORM `''`|外部密钥引用，与密钥密文二选一|
|`encrypted_key`|`text`|否|ORM `''`|供应商密钥密文，使用外部引用时留空|
|`enabled`|`boolean`|否|ORM `True`|是否允许新调用使用该连接|
|`created_at`|`timestamptz`|否|ORM `创建时间`|连接版本创建时间|

- **主键** `PRIMARY KEY (id)`

### open_media_connections

**媒体连接** · `hidata_common` · 沿用。保留历史媒体执行配置。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|媒体连接版本标识|
|`label`|`varchar(120)`|否|—|管理员识别连接的名称|
|`protocol`|`varchar(32)`|否|ORM `'wavespeed_v3'`|媒体调用协议及版本|
|`task_type`|`varchar(32)`|否|—|该连接可执行的任务类型|
|`base_url`|`varchar(1024)`|否|—|上游服务基础地址|
|`upstream_model`|`varchar(180)`|否|—|上游模型名称或路径|
|`lane_id`|`varchar(160)`|否|ORM `''`|协议允许时指定的上游通道标识|
|`prompt_field`|`varchar(64)`|否|ORM `'prompt'`|上游接收提示词的字段名|
|`image_field`|`varchar(64)`|否|ORM `'image'`|上游接收图像的字段名|
|`parameter_map`|`jsonb`|否|ORM `dict()`|平台参数名到上游参数名的映射|
|`catalog`|`jsonb`|否|ORM `dict()`|运行时协议导入的能力描述与映射约束|
|`secret_ref`|`varchar(128)`|否|ORM `''`|外部密钥引用，与密钥密文二选一|
|`encrypted_key`|`text`|否|ORM `''`|供应商密钥密文，使用外部引用时留空|
|`enabled`|`boolean`|否|ORM `True`|是否允许新调用使用该连接|
|`created_at`|`timestamptz`|否|ORM `创建时间`|连接版本创建时间|

- **主键** `PRIMARY KEY (id)`

### open_model_publications

**模型发布** · `hidata_common` · 沿用。维护稳定标识、当前版本和上下架。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|公开模型发布记录编号|
|`public_id`|`varchar(100)`|否|—|客户端使用的唯一公开模型标识|
|`model_id`|`bigint`|否|—|当前发布对应的内部模型|
|`task_type`|`varchar(32)`|否|ORM `'text_to_image'`|当前公开操作类型|
|`open_image_connection_id`|`uuid`|是|—|当前绑定的图片连接 UUID|
|`open_media_connection_id`|`uuid`|是|—|当前绑定的媒体连接 UUID|
|`display_name`|`varchar(100)`|否|—|向用户展示的模型名称|
|`description`|`text`|否|ORM `''`|公开模型介绍|
|`defaults`|`jsonb`|否|ORM `dict()`|公开请求的默认参数|
|`parameters`|`jsonb`|否|ORM `dict()`|公开参数及可选值、范围约束|
|`input_schema`|`jsonb`|否|ORM `dict()`|动态输入结构与必填规则|
|`active_version`|`integer`|否|ORM `1`|当前生效的发布版本号|
|`enabled`|`boolean`|否|ORM `False`|是否向符合条件的用户开放调用|
|`supplier_sync_state`|`jsonb`|否|ORM `dict()`|上游目录同步状态，独立于执行版本|
|`created_at`|`timestamptz`|否|ORM `创建时间`|首次创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|发布配置最近更新时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (public_id)`
- **外键** `FOREIGN KEY (model_id) REFERENCES ai_models(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((active_version >= 0))`
- **索引** `CREATE INDEX open_model_publications_model_id_c77e7086 ON open_model_publications USING btree (model_id)`
- **索引** `CREATE INDEX open_model_publications_public_id_5f0c9cc4_like ON open_model_publications USING btree (public_id varchar_pattern_ops)`

### open_model_publication_versions

**发布版本** · `hidata_common` · 沿用。保留历史执行快照和旧连接引用。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`integer`|否|IDENTITY BY DEFAULT|发布版本记录编号|
|`publication_id`|`bigint`|否|—|所属公开模型|
|`model_id`|`bigint`|否|—|该版本固定的内部模型|
|`open_image_connection_id`|`uuid`|是|—|该版本固定的图片连接 UUID|
|`open_media_connection_id`|`uuid`|是|—|该版本固定的媒体连接 UUID|
|`version`|`integer`|否|—|同一发布内唯一的版本序号|
|`snapshot`|`jsonb`|否|—|发布时的参数、连接标识、计价规则及销售配置快照|
|`created_at`|`timestamptz`|否|ORM `创建时间`|该版本写入时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (publication_id, version)`
- **外键** `FOREIGN KEY (model_id) REFERENCES ai_models(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (publication_id) REFERENCES open_model_publications(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((version >= 0))`
- **索引** `CREATE INDEX open_model_publication_versions_model_id_7677d70a ON open_model_publication_versions USING btree (model_id)`
- **索引** `CREATE INDEX open_model_publication_versions_publication_id_6245a115 ON open_model_publication_versions USING btree (publication_id)`

### model_aliases

**模型别名** · `hs_mm` · P0。把外部名称解析到唯一发布。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`alias`|`varchar(100)`|否|—|客户可见别名|
|`publication_id`|`bigint`|否|—|唯一目标，禁止别名链|
|`enabled`|`boolean`|否|`false`|是否可解析|

- **主键** `PRIMARY KEY (alias)`
- **外键** `FOREIGN KEY (publication_id) REFERENCES open_model_publications(id)`
- **检查** `CHECK (((alias)::text ~ '^[a-z0-9][a-z0-9._-]{0,99}$'::text))`
- **索引** `CREATE INDEX alias_target ON model_aliases USING btree (publication_id)`

### modalities

**模态字典** · `hs_mm` · P0。登记媒体和辅助文本编码。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`code`|`text`|否|—|可扩展的介质编码|
|`title`|`text`|否|—|介质名称|

- **主键** `PRIMARY KEY (code)`
- **检查** `CHECK ((code ~ '^[a-z][a-z0-9_]{0,39}$'::text))`

### capabilities

**能力组合** · `hs_mm` · P0。按发布版本区分业务、处理方式与参数。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|能力配置标识|
|`publication_id`|`bigint`|否|—|对外模型|
|`version`|`integer`|否|—|锁定已有发布版本|
|`family`|`text`|否|—|业务分类，不代表输入输出|
|`operation`|`text`|否|—|任务操作，如 asr、video_extend|
|`profile`|`text`|否|`'default'::text`|互斥输入组合的名称|
|`execution`|`text`|否|—|处理模式|
|`parameters`|`jsonb`|否|`'{}'::jsonb`|该组合的附加参数约束|
|`enabled`|`boolean`|否|`false`|通过发布校验后启用|
|`sealed`|`boolean`|否|`false`|首次上架后规格永久封存|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (publication_id, version, operation, profile, execution)`
- **外键** `FOREIGN KEY (publication_id, version) REFERENCES open_model_publication_versions(publication_id, version)`
- **检查** `CHECK ((execution = ANY (ARRAY['sync'::text, 'async'::text, 'stream'::text])))` · `CHECK ((family = ANY (ARRAY['image'::text, 'audio'::text, 'video'::text, 'multimodal'::text])))` · `CHECK ((operation ~ '^[a-z][a-z0-9_]{0,63}$'::text))` · `CHECK ((jsonb_typeof(parameters) = 'object'::text))` · `CHECK ((version > 0))`

### ports

**输入输出槽位** · `hs_mm` · P0。声明模态方向、角色、数量及限值。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`capability_id`|`bigint`|否|—|所属能力组合|
|`direction`|`text`|否|—|输入或输出|
|`role`|`text`|否|—|语义槽位，如首帧、参考声或字幕|
|`modality`|`text`|否|—|该槽位承载的模态|
|`min_count`|`integer`|否|`1`|最少件数，零为可选|
|`max_count`|`integer`|否|`1`|最多件数|
|`constraints_json`|`jsonb`|否|`'{}'::jsonb`|MIME、尺寸、秒数等可变上限|

- **主键** `PRIMARY KEY (capability_id, direction, role)`
- **唯一** `UNIQUE (capability_id, direction, role, modality)`
- **外键** `FOREIGN KEY (capability_id) REFERENCES capabilities(id)` · `FOREIGN KEY (modality) REFERENCES modalities(code)`
- **检查** `CHECK ((min_count <= max_count))` · `CHECK ((jsonb_typeof(constraints_json) = 'object'::text))` · `CHECK ((direction = ANY (ARRAY['in'::text, 'out'::text])))` · `CHECK ((max_count > 0))` · `CHECK ((min_count >= 0))` · `CHECK ((role <> ''::text))`

### provider_accounts

**供应商账号** · `hs_mm` · P0。区分合同账号、新单开关。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|上游租户或合同账号|
|`provider_id`|`bigint`|否|—|供应商|
|`account_code`|`text`|否|—|非敏感合同别名|
|`enabled`|`boolean`|否|`false`|允许发起新任务|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (id, provider_id)` · `UNIQUE (provider_id, account_code)`
- **外键** `FOREIGN KEY (provider_id) REFERENCES ai_providers(id)`

### provider_models

**供应商模型** · `hs_mm` · P0。上游产品及其版本清单。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|供应商产品标识|
|`provider_id`|`bigint`|否|—|供应商|
|`upstream_code`|`text`|否|—|上游模型名或部署名|
|`revision`|`text`|否|—|上游版本，固定记录|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (id, provider_id)` · `UNIQUE (provider_id, upstream_code, revision)`
- **外键** `FOREIGN KEY (provider_id) REFERENCES ai_providers(id)`
- **检查** `CHECK ((upstream_code <> ''::text))`

### channels

**渠道修订** · `hs_mm` · P0。固定端点、协议和密钥版本。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|渠道配置修订标识|
|`provider_id`|`bigint`|否|—|跨账号、模型同源性约束|
|`account_id`|`bigint`|否|—|使用的上游账号|
|`code`|`text`|否|—|区分地区或线路|
|`revision`|`integer`|否|—|轮换时追加新修订|
|`endpoint`|`text`|否|—|HTTPS 固定入口，不带查询令牌|
|`protocol`|`text`|否|—|适配器协议代码|
|`secret_ref`|`text`|是|—|外部密钥系统的版本化引用|
|`ciphertext`|`bytea`|是|—|信封加密密文，含随机数及认证标签|
|`kek_version`|`text`|是|—|加密主密钥版本引用|
|`state`|`text`|否|`'disabled'::text`|新单开关及排空|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (account_id, code, revision)` · `UNIQUE (id, provider_id)`
- **外键** `FOREIGN KEY (account_id, provider_id) REFERENCES provider_accounts(id, provider_id)`
- **检查** `CHECK ((((secret_ref IS NOT NULL) AND (btrim(secret_ref) <> ''::text) AND (ciphertext IS NULL) AND (kek_version IS NULL)) OR ((secret_ref IS NULL) AND (ciphertext IS NOT NULL) AND (octet_length(ciphertext) > 0) AND (kek_version IS NOT NULL) AND (btrim(kek_version) <> ''::text))))` · `CHECK ((endpoint ~ '^https://[^/@?#[:space:]]+(/[^?#[:space:]]*)?$'::text))` · `CHECK ((revision > 0))` · `CHECK ((state = ANY (ARRAY['enabled'::text, 'draining'::text, 'disabled'::text])))`

### routes

**能力与渠道映射** · `hs_mm` · P0。绑定上游产品、能力、流量权重和优先级。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|候选通道绑定|
|`capability_id`|`bigint`|否|—|发布能力|
|`provider_id`|`bigint`|否|—|同时约束渠道与供应商模型|
|`channel_id`|`bigint`|否|—|指定渠道修订|
|`provider_model_id`|`bigint`|否|—|上游模型修订|
|`priority`|`smallint`|否|`100`|越小越优先|
|`weight`|`integer`|否|`1`|同优先级流量权重|
|`parameter_map`|`jsonb`|否|`'{}'::jsonb`|参数名映射白名单|
|`enabled`|`boolean`|否|`false`|是否加入候选|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (capability_id, channel_id, provider_model_id)` · `UNIQUE (id, capability_id)` · `UNIQUE (id, channel_id)`
- **外键** `FOREIGN KEY (capability_id) REFERENCES capabilities(id)` · `FOREIGN KEY (channel_id, provider_id) REFERENCES channels(id, provider_id)` · `FOREIGN KEY (provider_model_id, provider_id) REFERENCES provider_models(id, provider_id)`
- **检查** `CHECK ((jsonb_typeof(parameter_map) = 'object'::text))` · `CHECK ((priority >= 0))` · `CHECK (((weight >= 1) AND (weight <= 1000000)))`
- **索引** `CREATE INDEX route_channel ON routes USING btree (channel_id)`
- **索引** `CREATE INDEX route_select ON routes USING btree (capability_id, priority, id) WHERE enabled`

### channel_health

**渠道健康** · `hs_mm` · P0。保存最新观测与熔断状态。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`channel_id`|`bigint`|否|—|渠道修订|
|`state`|`text`|否|—|熔断及恢复状态|
|`consecutive_failures`|`integer`|否|`0`|连续错误|
|`latency_ms`|`integer`|是|—|近期延迟估值|
|`probe_after`|`timestamptz`|是|—|允许下次试探时间|
|`observed_at`|`timestamptz`|否|`now()`|最新采样时间|

- **主键** `PRIMARY KEY (channel_id)`
- **外键** `FOREIGN KEY (channel_id) REFERENCES channels(id)`
- **检查** `CHECK (((state <> 'open'::text) OR (probe_after IS NOT NULL)))` · `CHECK ((consecutive_failures >= 0))` · `CHECK ((latency_ms >= 0))` · `CHECK ((state = ANY (ARRAY['healthy'::text, 'open'::text, 'half_open'::text, 'degraded'::text])))`

## 套餐与交易

### plans

**套餐及价格等级** · `hidata_common` · 沿用。维护订阅价格、周期积分和使用权益。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|套餐编号|
|`code`|`varchar(50)`|否|—|套餐唯一代码，如免费套餐 free|
|`name`|`varchar(100)`|否|—|套餐展示名称|
|`description`|`text`|是|—|套餐权益说明|
|`monthly_points`|`bigint`|否|ORM `0`|每月发放的积分数|
|`price_amount`|`numeric(12,2)`|否|ORM `0`|套餐标价，单位由币种决定|
|`currency`|`varchar(10)`|否|ORM `'CNY'`|套餐计价币种|
|`max_concurrent_tasks`|`integer`|否|ORM `1`|套餐配置的最大并发任务数|
|`max_tasks_per_day`|`integer`|是|—|套餐配置的每日任务上限|
|`features`|`jsonb`|否|ORM `dict()`|其他套餐权益|
|`status`|`smallint`|否|ORM `1`|套餐可用状态|
|`created_at`|`timestamptz`|否|ORM `创建时间`|套餐创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|套餐最近修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (code)`
- **索引** `CREATE INDEX plans_code_40a2d32f_like ON plans USING btree (code varchar_pattern_ops)`

### user_subscriptions

**用户订阅** · `hidata_common` · 沿用。记录套餐有效期与权益快照。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|订阅记录编号|
|`user_id`|`bigint`|否|—|订阅用户|
|`plan_id`|`bigint`|否|—|所订套餐|
|`status`|`varchar(20)`|否|ORM `'active'`|订阅状态|
|`started_at`|`timestamptz`|否|ORM `创建时间`|订阅开始时间|
|`expired_at`|`timestamptz`|是|—|订阅到期时间，长期有效时可为空|
|`metadata`|`jsonb`|否|ORM `dict()`|订阅来源及扩展信息|
|`created_at`|`timestamptz`|否|ORM `创建时间`|订阅记录创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|订阅最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (plan_id) REFERENCES plans(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX user_subscriptions_plan_id_0aa42e7e ON user_subscriptions USING btree (plan_id)`
- **索引** `CREATE INDEX user_subscriptions_user_id_e167da00 ON user_subscriptions USING btree (user_id)`

### orders

**充值与套餐订单** · `hidata_common` · 沿用。用户侧幂等交易和产品快照。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|订单内部编号|
|`order_no`|`varchar(64)`|否|—|唯一商户订单号|
|`user_id`|`bigint`|否|—|下单用户|
|`idempotency_key`|`varchar(128)`|是|—|同一用户创建订单的幂等键|
|`request_hash`|`varchar(64)`|是|—|下单请求 SHA-256 摘要|
|`order_type`|`varchar(50)`|否|—|业务类型，如积分充值或套餐购买|
|`plan_id`|`bigint`|是|—|购买的套餐，积分充值可为空|
|`subject`|`varchar(200)`|否|—|订单标题|
|`grant_points`|`bigint`|否|ORM `0`|支付成功后应发放的积分数量|
|`amount`|`numeric(12,2)`|否|ORM `0`|订单应付金额|
|`currency`|`varchar(10)`|否|ORM `'CNY'`|订单结算币种|
|`status`|`varchar(20)`|否|ORM `'pending'`|待付、已付、取消、过期或退款等订单状态|
|`product_snapshot`|`jsonb`|否|ORM `dict()`|下单时固定的商品名称、价格、积分及权益|
|`expired_at`|`timestamptz`|是|—|订单支付截止时间|
|`paid_at`|`timestamptz`|是|—|确认支付成功时间|
|`cancelled_at`|`timestamptz`|是|—|订单取消时间|
|`refunded_at`|`timestamptz`|是|—|订单退款时间|
|`metadata`|`jsonb`|否|ORM `dict()`|订单其他业务上下文|
|`created_at`|`timestamptz`|否|ORM `创建时间`|订单创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|订单最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (order_no)` · `UNIQUE (user_id, idempotency_key)`
- **外键** `FOREIGN KEY (plan_id) REFERENCES plans(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((amount >= (0)::numeric))` · `CHECK ((grant_points >= 0))`
- **索引** `CREATE INDEX orders_order_no_55f1835f_like ON orders USING btree (order_no varchar_pattern_ops)`
- **索引** `CREATE INDEX orders_plan_id_312ab50c ON orders USING btree (plan_id)`
- **索引** `CREATE INDEX orders_user_id_7e2523fb ON orders USING btree (user_id)`

### payments

**支付记录** · `hidata_common` · 沿用。区分支付尝试、到账和退款。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|支付尝试内部编号|
|`payment_no`|`varchar(64)`|否|—|唯一商户支付流水号|
|`order_id`|`bigint`|否|—|所属订单，可有多次支付尝试|
|`user_id`|`bigint`|否|—|付款用户|
|`channel`|`varchar(50)`|否|—|支付渠道代码|
|`amount`|`numeric(12,2)`|否|—|本次渠道支付金额|
|`currency`|`varchar(10)`|否|ORM `'CNY'`|支付币种|
|`status`|`varchar(20)`|否|ORM `'pending'`|本次支付尝试的处理状态|
|`third_party_trade_no`|`varchar(128)`|是|—|支付渠道返回的交易编号|
|`failure_code`|`varchar(100)`|是|—|渠道支付失败代码|
|`failure_message`|`text`|是|—|支付失败说明|
|`paid_at`|`timestamptz`|是|—|支付成功时间|
|`notified_at`|`timestamptz`|是|—|渠道通知记录时间|
|`closed_at`|`timestamptz`|是|—|支付尝试关闭时间|
|`refunded_at`|`timestamptz`|是|—|支付退款时间|
|`metadata`|`jsonb`|否|ORM `dict()`|脱敏后的支付附加信息|
|`created_at`|`timestamptz`|否|ORM `创建时间`|支付尝试创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|支付记录最近修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (payment_no)`
- **外键** `FOREIGN KEY (order_id) REFERENCES orders(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((amount >= (0)::numeric))`
- **索引** `CREATE INDEX payments_order_id_6086ad70 ON payments USING btree (order_id)`
- **索引** `CREATE INDEX payments_payment_no_4e6119b4_like ON payments USING btree (payment_no varchar_pattern_ops)`
- **索引** `CREATE INDEX payments_user_id_189b9948 ON payments USING btree (user_id)`
- **索引** `CREATE UNIQUE INDEX uq_payment_channel_third_party_trade_no ON payments USING btree (channel, third_party_trade_no) WHERE (third_party_trade_no IS NOT NULL)`
- **索引** `CREATE UNIQUE INDEX uq_payment_order_channel_active ON payments USING btree (order_id, channel) WHERE ((status)::text = ANY ((ARRAY['pending'::varchar, 'processing'::varchar])::text[]))`
- **索引** `CREATE UNIQUE INDEX uq_payment_order_success ON payments USING btree (order_id) WHERE ((status)::text = 'success'::text)`

### user_point_accounts

**积分钱包** · `hidata_common` · 沿用。唯一可用和冻结余额。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|积分钱包编号|
|`user_id`|`bigint`|否|—|钱包所属用户，每人一个|
|`balance`|`bigint`|否|ORM `0`|当前可用积分，冻结时已扣减|
|`frozen_balance`|`bigint`|否|ORM `0`|已从可用余额转出的在途冻结积分|
|`created_at`|`timestamptz`|否|ORM `创建时间`|钱包开户时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|余额最近修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (user_id)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK (((balance >= 0) AND (frozen_balance >= 0)))`

### point_transactions

**积分流水** · `hidata_common` · 沿用。充值、冻结、退差、退款和批次分配。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|积分流水内部编号|
|`user_id`|`bigint`|否|—|发生积分变动的用户|
|`transaction_no`|`varchar(64)`|否|—|唯一积分流水号|
|`transaction_type`|`varchar(50)`|否|—|积分变动类型，如冻结、退差额、退款或充值|
|`change_amount`|`bigint`|否|—|可用积分的带符号变动量|
|`balance_after`|`bigint`|否|—|本次变动后的可用积分|
|`related_type`|`varchar(50)`|是|—|关联业务类别，如 generate_task|
|`related_id`|`bigint`|是|—|关联业务的整数主键，任务场景取 generate_tasks.id|
|`description`|`text`|是|—|面向用户的流水说明|
|`metadata`|`jsonb`|否|ORM `dict()`|业务单号、冻结或结算状态和积分计算证据|
|`created_at`|`timestamptz`|否|ORM `创建时间`|流水首次入账时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (transaction_no)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX point_transactions_transaction_no_f5dcac5c_like ON point_transactions USING btree (transaction_no varchar_pattern_ops)`
- **索引** `CREATE INDEX point_transactions_user_id_2df46890 ON point_transactions USING btree (user_id)`
- **索引** `CREATE UNIQUE INDEX uq_point_transaction_related_business ON point_transactions USING btree (user_id, transaction_type, related_type, related_id) WHERE (related_id IS NOT NULL)`

### provider_balance_accounts

**上游运营余额** · `hidata_common` · 沿用。记录按运营代码统计的供应商余额。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`code`|`varchar(50)`|否|—|供应商核算代码|
|`name`|`varchar(100)`|否|—|供应商账户展示名称|
|`balance`|`numeric(20,6)`|否|ORM `0`|运营侧人民币核算余额，允许显示欠款|
|`alert_email`|`varchar(254)`|否|ORM `''`|低余额预警收件地址|
|`enabled`|`boolean`|否|ORM `True`|是否启用邮件提醒，关闭不停止成本核算|
|`tracking_started_at`|`timestamptz`|否|—|开始计入调用成本的时间|
|`last_synced_at`|`timestamptz`|是|—|最近完成账务同步的时间|
|`last_alert_at`|`timestamptz`|是|—|最近成功发送余额预警的时间|
|`last_alert_error`|`varchar(300)`|否|ORM `''`|最近的预警发送失败原因|
|`alert_claimed_at`|`timestamptz`|是|—|当前发送者认领预警的时间|
|`created_at`|`timestamptz`|否|ORM `创建时间`|供应商核算账户创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|核算账户最近修改时间|

- **主键** `PRIMARY KEY (code)`
- **索引** `CREATE INDEX provider_balance_accounts_code_54020cea_like ON provider_balance_accounts USING btree (code varchar_pattern_ops)`

### provider_balance_calls

**上游成本兼容记录** · `hidata_common` · 沿用。保留原任务级成本及来源。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`task_id`|`varchar(64)`|否|—|对外任务编号，现表每任务最多一条核算记录|
|`provider_code`|`varchar(50)`|否|—|实际归属的供应商代码|
|`model_code`|`varchar(100)`|否|—|用于成本归集的模型代码|
|`model_name`|`varchar(100)`|否|—|核算时记录的模型名称|
|`provider_request_id`|`varchar(255)`|否|ORM `''`|供应商请求号或上游作业号|
|`status`|`varchar(20)`|否|—|该任务最近同步的业务状态|
|`billable`|`boolean`|否|ORM `False`|依据上游成功证据判定是否需计入成本|
|`cost_cny`|`numeric(20,6)`|是|—|该任务供应商成本，人民币元，未知保留空值|
|`cost_source`|`varchar(20)`|否|ORM `'missing'`|成本依据，如已结算、估算或缺失|
|`manual_override`|`boolean`|否|ORM `False`|成本是否已经人工核定|
|`debited_cny`|`numeric(20,6)`|否|ORM `0`|已在供应商核算账户扣除的人民币金额|
|`occurred_at`|`timestamptz`|否|—|调用归属的业务时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|成本记录最近校正时间|

- **主键** `PRIMARY KEY (task_id)`
- **索引** `CREATE INDEX provider_balance_calls_occurred_at_2ab23dc2 ON provider_balance_calls USING btree (occurred_at)`
- **索引** `CREATE INDEX provider_balance_calls_provider_code_6ec6af48 ON provider_balance_calls USING btree (provider_code)`
- **索引** `CREATE INDEX provider_balance_calls_provider_code_6ec6af48_like ON provider_balance_calls USING btree (provider_code varchar_pattern_ops)`
- **索引** `CREATE INDEX provider_balance_calls_task_id_62ab8364_like ON provider_balance_calls USING btree (task_id varchar_pattern_ops)`

### provider_balance_transactions

**上游余额流水** · `hidata_common` · 沿用。记录供应商账户变动。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|供应商资金变动记录编号|
|`provider_code`|`varchar(50)`|否|—|供应商核算账户代码|
|`kind`|`varchar(20)`|否|—|变动类型，如用量扣减或成本更正|
|`amount`|`numeric(20,6)`|否|—|本次人民币余额变动额，带正负号|
|`balance_before`|`numeric(20,6)`|否|—|变动前人民币核算余额|
|`balance_after`|`numeric(20,6)`|否|—|变动后人民币核算余额|
|`task_id`|`varchar(64)`|否|ORM `''`|触发变动的公开任务编号，无关联时为空串|
|`request_id`|`varchar(64)`|是|—|请求去重标识，供需要幂等的账务操作使用|
|`actor`|`varchar(100)`|否|ORM `''`|发起操作的主体|
|`note`|`varchar(300)`|否|ORM `''`|调账或变动原因|
|`created_at`|`timestamptz`|否|ORM `创建时间`|供应商账务变动时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (request_id)`
- **索引** `CREATE INDEX provider_balance_transactions_provider_code_edd10058 ON provider_balance_transactions USING btree (provider_code)`
- **索引** `CREATE INDEX provider_balance_transactions_provider_code_edd10058_like ON provider_balance_transactions USING btree (provider_code varchar_pattern_ops)`
- **索引** `CREATE INDEX provider_balance_transactions_request_id_4cd26a73_like ON provider_balance_transactions USING btree (request_id varchar_pattern_ops)`

## 计价与资金

### meters

**计量字典** · `hs_mm` · P1。明确原单位与允许的测量来源。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`code`|`text`|否|—|原始计量编码|
|`unit`|`text`|否|—|计量单位，毫秒等以整数传递|
|`source`|`text`|否|—|允许的用量来源|
|`description`|`text`|否|—|取值口径|

- **主键** `PRIMARY KEY (code)`
- **检查** `CHECK ((code ~ '^[a-z][a-z0-9_.]{1,79}$'::text))` · `CHECK ((source = ANY (ARRAY['platform'::text, 'upstream'::text, 'either'::text])))`

### tariffs

**价目版本** · `hs_mm` · P1。按套餐或渠道锁定生效价格。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|不可复用的价目版本|
|`capability_id`|`bigint`|否|—|模型版本及能力|
|`side`|`text`|否|—|平台售价或供应商成本|
|`plan_id`|`bigint`|是|—|套餐等级，空为基准价|
|`route_id`|`bigint`|是|—|采购合同所对的渠道映射|
|`currency`|`varchar(3)`|否|—|原币种，售价统一 CNY|
|`multiplier`|`exact_amount`|是|—|有值时售价取成功尝试的实际成本乘倍率|
|`starts_at`|`timestamptz`|否|—|含起点，到下一版生效前|
|`enabled`|`boolean`|否|`true`|停售用一条禁用版本表示|
|`sealed`|`boolean`|否|`false`|冻结价格和费率，启用前须封版|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE NULLS NOT DISTINCT (capability_id, side, plan_id, route_id, starts_at)`
- **外键** `FOREIGN KEY (capability_id) REFERENCES capabilities(id)` · `FOREIGN KEY (plan_id) REFERENCES plans(id)` · `FOREIGN KEY (route_id, capability_id) REFERENCES routes(id, capability_id)`
- **检查** `CHECK ((((side = 'sale'::text) AND (route_id IS NULL) AND ((currency)::text = 'CNY'::text)) OR ((side = 'cost'::text) AND (route_id IS NOT NULL) AND (plan_id IS NULL) AND (multiplier IS NULL))))` · `CHECK (((currency)::text ~ '^[A-Z]{3}$'::text))` · `CHECK (((multiplier)::numeric > (0)::numeric))` · `CHECK ((side = ANY (ARRAY['sale'::text, 'cost'::text])))` · `CHECK (isfinite(starts_at))`

### rates

**费率明细** · `hs_mm` · P1。组合计费维度、规格和计价块。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`tariff_id`|`bigint`|否|—|价格版本|
|`meter`|`text`|否|—|独立计量维度|
|`variant`|`text`|否|`'base'::text`|确定的规格档，如 1024x1024.hd|
|`step`|`bigint`|否|`1`|每计价块含多少原始单位，块数向上取整|
|`unit_price`|`exact_amount`|否|—|每块原币单价|
|`required`|`boolean`|否|`true`|该维度不可缺报，零用量也应显式提交|

- **主键** `PRIMARY KEY (tariff_id, meter, variant)`
- **外键** `FOREIGN KEY (meter) REFERENCES meters(code)` · `FOREIGN KEY (tariff_id) REFERENCES tariffs(id)`
- **检查** `CHECK ((step > 0))` · `CHECK ((variant <> ''::text))`

### cost_receipts

**采购实扣凭证** · `hs_mm` · P1。独立记录每次尝试的实付金额与汇率。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`attempt_id`|`bigint`|否|—|每次提交的唯一确认成本|
|`receipt_ref`|`varchar(256)`|否|—|账号主键/稳定账单行号或回执摘要|
|`currency`|`varchar(3)`|否|—|供应商结算原币种|
|`amount`|`exact_amount`|否|—|实际成本，未知时整行缺失|
|`fx_to_cny`|`exact_amount`|否|—|结算锁定汇率|
|`recorded_at`|`timestamptz`|否|`now()`|核验时间|

- **主键** `PRIMARY KEY (attempt_id)`
- **唯一** `UNIQUE (receipt_ref)`
- **外键** `FOREIGN KEY (attempt_id) REFERENCES attempts(id)`
- **检查** `CHECK ((((currency)::text <> 'CNY'::text) OR ((fx_to_cny)::numeric = (1)::numeric)))` · `CHECK (((currency)::text ~ '^[A-Z]{3}$'::text))` · `CHECK (((fx_to_cny)::numeric > (0)::numeric))` · `CHECK (((receipt_ref)::text ~ '^[0-9]+/[^[:space:]]+$'::text))`

### bill_lines

**计费行** · `hs_mm` · P1。按版本和规格累计原始数量。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`accepted_at`|`timestamptz`|否|—|原请求受理时间|
|`request_id`|`uuid`|否|—|逻辑请求|
|`line_no`|`integer`|否|—|整单唯一行号|
|`attempt_id`|`bigint`|是|—|采购行必填，销售行为空|
|`tariff_id`|`bigint`|否|—|已封版价目|
|`meter`|`text`|否|—|计量维度|
|`variant`|`text`|否|`'base'::text`|规格档，来自受理配置和回执|
|`quantity`|`bigint`|否|—|最终原始数量，分数单位改用更细粒度|
|`source`|`text`|否|—|采集方|
|`evidence_ref`|`text`|否|—|已校验回执或测量摘要|

- **主键** `PRIMARY KEY (request_id, accepted_at, line_no)`
- **唯一** `UNIQUE NULLS NOT DISTINCT (request_id, accepted_at, attempt_id, meter, variant)`
- **外键** `FOREIGN KEY (attempt_id, request_id) REFERENCES attempts(id, request_id)` · `FOREIGN KEY (request_id, accepted_at) REFERENCES requests(id, created_at)` · `FOREIGN KEY (tariff_id, meter, variant) REFERENCES rates(tariff_id, meter, variant)`
- **检查** `CHECK ((btrim(evidence_ref) <> ''::text))` · `CHECK ((line_no > 0))` · `CHECK ((quantity >= 0))` · `CHECK ((source = ANY (ARRAY['platform'::text, 'upstream'::text])))`
- **分区** 按 `accepted_at` 的 UTC 自然月做 RANGE。

### reservations

**请求预留** · `hs_mm` · P1。绑定任务及报价，驱动资金状态。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`request_id`|`uuid`|否|—|已绑定 GT 的受理请求，一请求最多一张预留单|
|`task_id`|`bigint`|否|—|原 generate_tasks 行主键，区别于公开 GT 任务号|
|`user_id`|`bigint`|否|—|扣款钱包所属用户，按应用所有者校验|
|`quoted_points`|`bigint`|否|—|受理时用户确认的整数积分上限，含零价任务|
|`point_value_cny`|`numeric`|否|—|受理时每积分人民币金额，保留原快照全部小数位|
|`state`|`text`|否|`'held'::text`|held 已冻结，captured 已清算，released 已全额解冻，refunded 清算后已全退|
|`calculated_points`|`bigint`|是|—|整单销售金额换算并上取整后的未封顶积分，仅发生清算后存在|
|`charged_points`|`bigint`|否|`0`|封顶后历史实扣，退款后仍保留。当前净扣仅 captured 时取此值|
|`created_at`|`timestamptz`|否|`statement_timestamp()`|预留建立时间|
|`hold_until`|`timestamptz`|否|`(statement_timestamp() + '24:00:00'::interval)`|待核查时间，默认 24 小时。过期不能单独作为释放凭据|
|`updated_at`|`timestamptz`|否|`statement_timestamp()`|最近一次资金状态变化时间|

- **主键** `PRIMARY KEY (request_id)`
- **唯一** `UNIQUE (task_id)`
- **外键** `FOREIGN KEY (request_id) REFERENCES requests(id)` · `FOREIGN KEY (task_id) REFERENCES generate_tasks(id)` · `FOREIGN KEY (user_id) REFERENCES user_point_accounts(user_id)`
- **检查** `CHECK ((calculated_points >= 0))` · `CHECK (((charged_points >= 0) AND (charged_points <= quoted_points)))` · `CHECK ((isfinite(hold_until) AND (hold_until > created_at)))` · `CHECK (
CASE
    WHEN (state = ANY (ARRAY['captured'::text, 'refunded'::text])) THEN ((calculated_points IS NOT NULL) AND (charged_points = LEAST(calculated_points, quoted_points)))
    ELSE ((calculated_points IS NULL) AND (charged_points = 0))
END)` · `CHECK (((point_value_cny > (0)::numeric) AND (point_value_cny < 'Infinity'::numeric)))` · `CHECK ((quoted_points >= 0))` · `CHECK ((state = ANY (ARRAY['held'::text, 'captured'::text, 'released'::text, 'refunded'::text])))`
- **索引** `CREATE INDEX reservations_owner_time ON reservations USING btree (user_id, created_at DESC, request_id)`
- **索引** `CREATE INDEX reservations_review ON reservations USING btree (hold_until, request_id) WHERE (state = 'held'::text)`

### reservation_events

**资金事件** · `hs_mm` · P1。逐动作核对可用与冻结两个变动。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`request_id`|`uuid`|否|—|预留单 ID，沿用请求 ID|
|`action`|`text`|否|—|hold 冻结，capture 清算并退差，release 解冻，refund 实扣全退|
|`transaction_id`|`bigint`|是|—|对应旧可用积分流水。零可用变动时不虚构流水|
|`delta_available`|`bigint`|否|—|本次可用积分增减，扣除为负|
|`delta_frozen`|`bigint`|否|—|本次冻结积分增减，冻结为正|
|`balance_after`|`bigint`|否|—|操作后可用积分|
|`frozen_after`|`bigint`|否|—|操作后全账户冻结积分|
|`reason`|`text`|是|—|释放或退款原因码，仅小写字母数字下划线，不存上游原文|
|`lot_snapshot`|`jsonb`|否|`'{}'::jsonb`|本次积分批次分配或退回的不可变凭据，兼容会员积分元数据|
|`recorded_by`|`text`|否|`SESSION_USER`|数据库会话账号，实际人或任务身份另记业务审计|
|`recorded_at`|`timestamptz`|否|`clock_timestamp()`|本次资金事件发生时间|

- **主键** `PRIMARY KEY (request_id, action)`
- **唯一** `UNIQUE (transaction_id)`
- **外键** `FOREIGN KEY (request_id) REFERENCES reservations(request_id)` · `FOREIGN KEY (transaction_id) REFERENCES point_transactions(id)`
- **检查** `CHECK ((action = ANY (ARRAY['hold'::text, 'capture'::text, 'release'::text, 'refund'::text])))` · `CHECK ((balance_after >= 0))` · `CHECK (((transaction_id IS NULL) = (delta_available = 0)))` · `CHECK (((reason IS NOT NULL) = (action = ANY (ARRAY['release'::text, 'refund'::text]))))` · `CHECK (
CASE action
    WHEN 'hold'::text THEN ((delta_available <= 0) AND (delta_frozen = (- delta_available)))
    WHEN 'capture'::text THEN ((delta_available >= 0) AND (delta_available <= (- delta_frozen)))
    WHEN 'release'::text THEN ((delta_available >= 0) AND (delta_frozen = (- delta_available)))
    WHEN 'refund'::text THEN ((delta_available > 0) AND (delta_frozen = 0))
    ELSE NULL::boolean
END)` · `CHECK ((frozen_after >= 0))` · `CHECK ((jsonb_typeof(lot_snapshot) = 'object'::text))` · `CHECK ((reason ~ '^[a-z][a-z0-9_]{0,63}$'::text))`
- **索引** `CREATE INDEX reservation_events_time ON reservation_events USING brin (recorded_at)`

## 请求与用量

### open_generations

**应用受理链接** · `hidata_common` · 沿用。按应用占用幂等键、保存请求与发布快照。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|开放平台受理记录 UUID|
|`application_id`|`uuid`|否|—|请求所属应用及幂等范围|
|`key_id`|`uuid`|是|—|调用时使用的密钥，控制台调用可为空|
|`task_id`|`bigint`|是|—|对应 generate_tasks.id，先占用幂等键再关联任务|
|`public_model`|`varchar(100)`|否|—|客户端提交的公开模型标识，可能为历史别名|
|`source`|`varchar(16)`|否|—|调用来源，api 或 playground|
|`idempotency_digest`|`varchar(64)`|否|—|客户端幂等键的 SHA-256 摘要，未提供时用随机值计算|
|`request_hash`|`varchar(64)`|否|—|规范化业务请求摘要，用于识别幂等键冲突|
|`snapshot`|`jsonb`|否|ORM `dict()`|受理时的发布、参数、输入文件、额度判定和计价证据|
|`created_at`|`timestamptz`|否|ORM `创建时间`|幂等受理记录创建时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (task_id)` · `UNIQUE (application_id, idempotency_digest)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (key_id) REFERENCES open_api_keys(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (task_id) REFERENCES generate_tasks(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX ix_open_gen_app_created ON open_generations USING btree (application_id, created_at DESC)`
- **索引** `CREATE INDEX open_generations_application_id_54de92c1 ON open_generations USING btree (application_id)`
- **索引** `CREATE INDEX open_generations_key_id_7deec715 ON open_generations USING btree (key_id)`

### requests

**业务请求** · `hs_mm` · P1。绑定身份、发布能力及售价，为事实表提供全局主键。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|—|业务请求号，已有 GT 时复用对外链接 UUID|
|`generation_id`|`uuid`|是|—|已受理调用的旧链接，非 GT 观测可空|
|`application_id`|`uuid`|否|—|访问和账务隔离边界|
|`user_id`|`bigint`|否|—|钱包所有者|
|`key_id`|`uuid`|是|—|具体凭据，控制台可空|
|`capability_id`|`bigint`|否|—|锁定的发布能力和执行方式|
|`plan_id`|`bigint`|是|—|受理时的套餐级别|
|`sale_tariff_id`|`bigint`|否|—|销售版本|
|`point_value_cny`|`exact_amount`|否|—|每积分人民币快照|
|`max_points`|`bigint`|是|—|客户确认的上限|
|`created_at`|`timestamptz`|否|`statement_timestamp()`|受理时间，明细按此归月|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (generation_id)` · `UNIQUE (id, capability_id)` · `UNIQUE (id, created_at)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id)` · `FOREIGN KEY (capability_id) REFERENCES capabilities(id)` · `FOREIGN KEY (generation_id) REFERENCES open_generations(id)` · `FOREIGN KEY (key_id) REFERENCES open_api_keys(id)` · `FOREIGN KEY (plan_id) REFERENCES plans(id)` · `FOREIGN KEY (sale_tariff_id) REFERENCES tariffs(id)` · `FOREIGN KEY (user_id) REFERENCES users(id)`
- **检查** `CHECK (((generation_id IS NULL) OR (generation_id = id)))` · `CHECK (isfinite(created_at))` · `CHECK ((max_points >= 0))` · `CHECK (((point_value_cny)::numeric > (0)::numeric))`
- **索引** `CREATE INDEX requests_app ON requests USING btree (application_id, created_at DESC, id DESC)`
- **索引** `CREATE INDEX requests_created ON requests USING brin (created_at)`
- **索引** `CREATE INDEX requests_key ON requests USING btree (key_id, created_at DESC) WHERE (key_id IS NOT NULL)`

### attempts

**供应商提交尝试** · `hs_mm` · P1。保留上游受理状态、成本版本与渠道。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|上游提交尝试主键，同一次轮询不新增|
|`request_id`|`uuid`|否|—|逻辑调用|
|`attempt_no`|`integer`|否|—|从 1 开始的提交序号|
|`capability_id`|`bigint`|否|—|约束请求与路由属于同一能力|
|`route_id`|`bigint`|否|—|选中路由|
|`channel_id`|`bigint`|否|—|固定回查渠道|
|`cost_tariff_id`|`bigint`|否|—|提交时锁定采购规则|
|`submit_key`|`uuid`|否|`gen_random_uuid()`|上游支持时沿用此幂等号|
|`state`|`text`|否|`'submitting'::text`|仅 rejected 证明未受理|
|`upstream_id`|`text`|是|—|上游任务号|
|`http_status`|`smallint`|是|—|上游 HTTP 状态|
|`error_code`|`text`|是|—|脱敏失败分类|
|`first_ms`|`bigint`|是|—|上游首响应延迟|
|`started_at`|`timestamptz`|否|`statement_timestamp()`|尝试发起时间|
|`finished_at`|`timestamptz`|是|—|明确终态时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (id, channel_id)` · `UNIQUE (id, request_id)` · `UNIQUE (request_id, attempt_no)` · `UNIQUE (submit_key)`
- **外键** `FOREIGN KEY (cost_tariff_id) REFERENCES tariffs(id)` · `FOREIGN KEY (request_id, capability_id) REFERENCES requests(id, capability_id)` · `FOREIGN KEY (route_id, capability_id) REFERENCES routes(id, capability_id)` · `FOREIGN KEY (route_id, channel_id) REFERENCES routes(id, channel_id)`
- **检查** `CHECK ((attempt_no > 0))` · `CHECK (((state = ANY (ARRAY['rejected'::text, 'succeeded'::text, 'failed'::text])) = (finished_at IS NOT NULL)))` · `CHECK ((finished_at >= started_at))` · `CHECK (((state <> 'accepted'::text) OR (upstream_id IS NOT NULL)))` · `CHECK (((state <> 'rejected'::text) OR ((upstream_id IS NULL) AND (error_code IS NOT NULL))))` · `CHECK ((first_ms >= 0))` · `CHECK (((http_status >= 100) AND (http_status <= 599)))` · `CHECK ((state = ANY (ARRAY['submitting'::text, 'rejected'::text, 'unknown'::text, 'accepted'::text, 'succeeded'::text, 'failed'::text])))` · `CHECK ((btrim(upstream_id) <> ''::text))`
- **索引** `CREATE UNIQUE INDEX one_uncleared_attempt ON attempts USING btree (request_id) WHERE (state <> 'rejected'::text)`
- **索引** `CREATE INDEX uncertain_attempt ON attempts USING btree (started_at) WHERE (state = ANY (ARRAY['unknown'::text, 'submitting'::text]))`
- **索引** `CREATE UNIQUE INDEX upstream_task ON attempts USING btree (channel_id, upstream_id) WHERE (upstream_id IS NOT NULL)`

### http_logs

**网关访问日志** · `hs_mm` · P1。区分传输请求、重放、拒绝和耗时。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`occurred_at`|`timestamptz`|否|`statement_timestamp()`|HTTP 到达时间|
|`trace_id`|`uuid`|否|`gen_random_uuid()`|单次传输追踪号|
|`request_id`|`uuid`|是|—|逻辑请求，拒绝或未解析时可空|
|`path_template`|`text`|否|—|路由模板，不含查询参数|
|`kind`|`text`|否|—|提交、轮询、下载、报价等|
|`outcome`|`text`|否|—|传输结果|
|`http_status`|`smallint`|否|—|网关应答码|
|`elapsed_ms`|`bigint`|否|—|本次 HTTP 总耗时|
|`first_ms`|`bigint`|是|—|首次响应毫秒数|
|`error_code`|`text`|是|—|标准化错误码|
|`safe_message`|`varchar(300)`|是|—|脱敏错误摘要|

- **主键** `PRIMARY KEY (occurred_at, trace_id)`
- **外键** `FOREIGN KEY (request_id) REFERENCES requests(id)`
- **检查** `CHECK (((first_ms >= 0) AND (first_ms <= elapsed_ms)))` · `CHECK ((elapsed_ms >= 0))` · `CHECK (((http_status >= 100) AND (http_status <= 599)))` · `CHECK ((outcome = ANY (ARRAY['accepted'::text, 'replayed'::text, 'ok'::text, 'rejected'::text, 'error'::text])))`
- **索引** `CREATE INDEX log_by_request ON ONLY http_logs USING btree (request_id, occurred_at DESC) WHERE (request_id IS NOT NULL)`
- **索引** `CREATE INDEX log_failures ON ONLY http_logs USING btree (error_code, occurred_at) WHERE (error_code IS NOT NULL)`
- **分区** 按 `occurred_at` 的 UTC 自然月做 RANGE。

### io_items

**实际输入输出** · `hs_mm` · P1。按方向记录每个逻辑媒体件或辅助文本。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`accepted_at`|`timestamptz`|否|—|请求受理时间|
|`request_id`|`uuid`|否|—|逻辑请求|
|`item_no`|`integer`|否|—|单内唯一的输入或输出件号|
|`capability_id`|`bigint`|否|—|绑定请求能力|
|`direction`|`text`|否|—|实际输入或输出|
|`role`|`text`|否|—|端口用途|
|`modality`|`text`|否|—|实际媒体类型，文本仅记录存在性|

- **主键** `PRIMARY KEY (request_id, accepted_at, item_no, modality)`
- **唯一** `UNIQUE (request_id, accepted_at, item_no)`
- **外键** `FOREIGN KEY (capability_id, direction, role, modality) REFERENCES ports(capability_id, direction, role, modality)` · `FOREIGN KEY (request_id, accepted_at) REFERENCES requests(id, created_at)` · `FOREIGN KEY (request_id, capability_id) REFERENCES requests(id, capability_id)`
- **检查** `CHECK ((item_no > 0))`
- **分区** 按 `accepted_at` 的 UTC 自然月做 RANGE。

### image_usage

**图片用量** · `hs_mm` · P1。每张图片实际尺寸与质量档。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`accepted_at`|`timestamptz`|否|—|受理月定位|
|`request_id`|`uuid`|否|—|逻辑请求|
|`item_no`|`integer`|否|—|一行对应一张图片|
|`modality`|`text`|是|生成 `'image'::text`|外键强制图片类型|
|`width_px`|`integer`|否|—|实测宽|
|`height_px`|`integer`|否|—|实测高|
|`quality`|`text`|是|—|质量档|
|`resolution`|`text`|是|—|上游分辨率档|

- **主键** `PRIMARY KEY (request_id, accepted_at, item_no)`
- **外键** `FOREIGN KEY (request_id, accepted_at, item_no, modality) REFERENCES io_items(request_id, accepted_at, item_no, modality)`
- **检查** `CHECK ((height_px > 0))` · `CHECK ((width_px > 0))`
- **分区** 按 `accepted_at` 的 UTC 自然月做 RANGE。

### audio_usage

**音频用量** · `hs_mm` · P1。按方向记录时长及供应商提供的音频计量。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`accepted_at`|`timestamptz`|否|—|受理月定位|
|`request_id`|`uuid`|否|—|逻辑请求|
|`item_no`|`integer`|否|—|音频件号|
|`modality`|`text`|是|生成 `'audio'::text`|外键强制音频类型|
|`duration_ms`|`bigint`|是|—|音频时长，方向见端口|
|`audio_tokens`|`bigint`|是|—|上游提供的该方向音频计量，无则 NULL|
|`receipt_ref`|`text`|是|—|上游计量凭据摘要|
|`sample_rate_hz`|`integer`|是|—|采样率|

- **主键** `PRIMARY KEY (request_id, accepted_at, item_no)`
- **外键** `FOREIGN KEY (request_id, accepted_at, item_no, modality) REFERENCES io_items(request_id, accepted_at, item_no, modality)`
- **检查** `CHECK ((audio_tokens >= 0))` · `CHECK (((duration_ms IS NOT NULL) OR (audio_tokens IS NOT NULL)))` · `CHECK (((audio_tokens IS NULL) OR ((receipt_ref IS NOT NULL) AND (receipt_ref <> ''::text))))` · `CHECK ((duration_ms >= 0))` · `CHECK ((sample_rate_hz > 0))`
- **分区** 按 `accepted_at` 的 UTC 自然月做 RANGE。

### video_usage

**视频用量** · `hs_mm` · P1。逐视频记录生成、封装时长及画幅和帧数。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`accepted_at`|`timestamptz`|否|—|受理月定位|
|`request_id`|`uuid`|否|—|逻辑请求|
|`item_no`|`integer`|否|—|视频件号|
|`modality`|`text`|是|生成 `'video'::text`|外键强制视频类型|
|`duration_ms`|`bigint`|否|—|输入或成片实测时长|
|`generated_ms`|`bigint`|是|—|计费生成时长，可与封装时长不同|
|`width_px`|`integer`|否|—|画面宽|
|`height_px`|`integer`|否|—|画面高|
|`resolution`|`text`|是|—|计价清晰度|
|`frame_count`|`bigint`|是|—|实际帧数，变帧率也记录原数|

- **主键** `PRIMARY KEY (request_id, accepted_at, item_no)`
- **外键** `FOREIGN KEY (request_id, accepted_at, item_no, modality) REFERENCES io_items(request_id, accepted_at, item_no, modality)`
- **检查** `CHECK ((duration_ms >= 0))` · `CHECK ((frame_count >= 0))` · `CHECK ((generated_ms >= 0))` · `CHECK ((height_px > 0))` · `CHECK ((width_px > 0))`
- **分区** 按 `accepted_at` 的 UTC 自然月做 RANGE。

### daily_usage

**用量日汇总** · `hs_mm` · P1。按应用、凭据和能力重算成功率与净积分。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`day_utc`|`date`|否|—|按受理日归属，UTC|
|`application_id`|`uuid`|否|—|统计应用|
|`key_id`|`uuid`|是|—|控制台为空|
|`capability_id`|`bigint`|否|—|模型能力及版本|
|`request_count`|`bigint`|否|—|去重业务笔数|
|`succeeded`|`bigint`|否|—|当前成功笔数|
|`net_points`|`numeric(38,0)`|否|—|退款后的净扣积分|
|`refreshed_at`|`timestamptz`|否|`statement_timestamp()`|最近重算时间|
|`id`|`bigint`|否|IDENTITY ALWAYS|汇总行内部标识|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE NULLS NOT DISTINCT (day_utc, application_id, key_id, capability_id)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id)` · `FOREIGN KEY (capability_id) REFERENCES capabilities(id)` · `FOREIGN KEY (key_id) REFERENCES open_api_keys(id)`
- **检查** `CHECK (((succeeded >= 0) AND (succeeded <= request_count)))` · `CHECK (((net_points >= (0)::numeric) AND (net_points < 'Infinity'::numeric)))` · `CHECK ((request_count >= 0))`
- **索引** `CREATE INDEX daily_app ON daily_usage USING btree (application_id, day_utc DESC)`

## 任务与文件

### generate_tasks

**生成任务** · `hidata_common` · 沿用。复用 GT 号、提交状态、进度、计价快照与结果。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|内部任务主键，供受理记录和输出引用|
|`task_id`|`varchar(64)`|否|—|对外展示及查询的唯一任务编号|
|`idempotency_key`|`varchar(128)`|是|—|用户范围内的任务幂等键|
|`request_hash`|`varchar(64)`|是|—|创建任务的请求摘要，校验幂等重放|
|`user_id`|`bigint`|否|—|任务归属用户|
|`model_id`|`bigint`|是|—|受理时选择的内部模型|
|`task_type`|`varchar(50)`|否|—|图像、音频或视频等具体处理操作|
|`status`|`varchar(20)`|否|ORM `'pending'`|业务执行状态，与投递状态分开|
|`progress`|`integer`|否|ORM `0`|任务完成进度百分比|
|`title`|`varchar(200)`|是|—|任务展示标题|
|`prompt`|`text`|是|—|辅助输入提示词，按敏感内容管理|
|`negative_prompt`|`text`|是|—|指定应避免生成内容的提示词|
|`params`|`jsonb`|否|ORM `dict()`|校验后的模型调用参数|
|`input_files`|`jsonb`|否|ORM `list()`|输入文件、角色与对象引用快照|
|`result_summary`|`jsonb`|否|ORM `dict()`|现有路由、上游作业检查点、阶段时间与结果摘要|
|`pricing_snapshot`|`jsonb`|否|ORM `dict()`|受理时固定的计价规则、汇率及结算上下文|
|`quoted_point`|`bigint`|否|ORM `0`|报价及预冻结积分数|
|`cost_point`|`bigint`|否|ORM `0`|最终实际扣收的积分数|
|`provider_task_id`|`varchar(255)`|是|—|上游已受理的作业编号|
|`dispatch_status`|`varchar(20)`|否|ORM `'pending'`|向 Celery 投递的状态|
|`dispatch_attempts`|`integer`|否|ORM `0`|投递至消息队列的尝试次数|
|`last_dispatch_at`|`timestamptz`|是|—|最近一次尝试投递时间|
|`last_celery_task_id`|`varchar(64)`|是|—|最近成功投递的 Celery 消息任务编号，仅供追踪|
|`dispatch_error`|`text`|是|—|内部记录的投递失败原因|
|`error_code`|`varchar(100)`|是|—|任务失败代码|
|`error_message`|`text`|是|—|任务失败说明，返回前需脱敏|
|`submitted_at`|`timestamptz`|否|ORM `创建时间`|任务提交时间|
|`started_at`|`timestamptz`|是|—|任务开始执行时间，也是现有执行权校验条件|
|`finished_at`|`timestamptz`|是|—|任务到达终态的时间|
|`created_at`|`timestamptz`|否|ORM `创建时间`|任务记录创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|任务最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (task_id)` · `UNIQUE (user_id, idempotency_key)`
- **外键** `FOREIGN KEY (model_id) REFERENCES ai_models(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((dispatch_attempts >= 0))` · `CHECK (((dispatch_status)::text = ANY ((ARRAY['pending'::varchar, 'published'::varchar, 'failed'::varchar])::text[])))` · `CHECK ((dispatch_attempts >= 0))`
- **索引** `CREATE INDEX generate_tasks_model_id_0fff12e3 ON generate_tasks USING btree (model_id)`
- **索引** `CREATE INDEX generate_tasks_task_id_4a772222_like ON generate_tasks USING btree (task_id varchar_pattern_ops)`
- **索引** `CREATE INDEX generate_tasks_user_id_557c15ea ON generate_tasks USING btree (user_id)`
- **索引** `CREATE INDEX idx_gen_task_dispatch ON generate_tasks USING btree (status, dispatch_status, submitted_at)`
- **索引** `CREATE INDEX idx_gen_task_user_status ON generate_tasks USING btree (user_id, status)`
- **索引** `CREATE INDEX idx_gen_task_user_submit ON generate_tasks USING btree (user_id, submitted_at)`

### generate_task_outputs

**任务输出** · `hidata_common` · 沿用。排列文件及识别结果。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|输出记录编号|
|`generation_task_pk`|`bigint`|否|—|指向 generate_tasks.id 的物理外键|
|`user_id`|`bigint`|否|—|输出归属用户|
|`output_type`|`varchar(50)`|否|—|本项输出的媒体或内容类型|
|`file_id`|`bigint`|是|—|输出文件引用，无文件的结果可为空|
|`content`|`text`|是|—|识别或理解等产生的文字结果|
|`metadata`|`jsonb`|否|ORM `dict()`|输出的扩展属性|
|`sort_order`|`integer`|否|ORM `0`|同一任务内的结果顺序|
|`created_at`|`timestamptz`|否|ORM `创建时间`|输出写入时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (generation_task_pk) REFERENCES generate_tasks(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (file_id) REFERENCES files(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX generate_task_outputs_file_id_7a574f0f ON generate_task_outputs USING btree (file_id)`
- **索引** `CREATE INDEX generate_task_outputs_generation_task_pk_ec4c7ff4 ON generate_task_outputs USING btree (generation_task_pk)`
- **索引** `CREATE INDEX generate_task_outputs_user_id_4688dabd ON generate_task_outputs USING btree (user_id)`

### files

**对象元数据** · `hidata_common` · 沿用。定位私有媒体并保存格式、大小及校验值。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|文件元数据编号|
|`user_id`|`bigint`|是|—|文件所有者，历史记录可为空|
|`file_name`|`varchar(255)`|否|—|系统保存的文件名|
|`original_name`|`varchar(255)`|是|—|用户上传时的原始名称|
|`file_type`|`varchar(50)`|是|—|图片、音频或视频等媒体分类|
|`mime_type`|`varchar(100)`|是|—|文件 MIME 类型|
|`file_ext`|`varchar(20)`|是|—|文件扩展名|
|`file_size`|`bigint`|是|—|文件大小，单位字节|
|`storage_type`|`varchar(50)`|否|ORM `'local'`|存储后端标识|
|`storage_path`|`text`|否|—|对象存储键或本地开发路径|
|`public_url`|`text`|是|—|历史公开地址，私有对象不持久化临时签名 URL|
|`checksum`|`varchar(128)`|是|—|文件内容校验值|
|`metadata`|`jsonb`|否|ORM `dict()`|宽高、时长等媒体属性及存储附加信息|
|`status`|`smallint`|否|ORM `1`|文件可用状态，1 表示可使用|
|`created_at`|`timestamptz`|否|ORM `创建时间`|文件记录创建时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX files_user_id_88f167df ON files USING btree (user_id)`

### open_application_files

**应用上传归属** · `hidata_common` · 沿用。校验直接上传文件的所属应用。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`file_id`|`bigint`|否|—|上传文件编号，每个上传文件绑定一个应用|
|`application_id`|`uuid`|否|—|有权使用该上传文件的应用|
|`created_at`|`timestamptz`|否|ORM `创建时间`|文件与应用绑定时间|

- **主键** `PRIMARY KEY (file_id)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (file_id) REFERENCES files(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX open_application_files_application_id_9d109ccb ON open_application_files USING btree (application_id)`

### file_policies

**文件访问与生命周期** · `hs_mm` · P2。约束应用、来源、有效期和删除确认。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`file_id`|`bigint`|否|—|原文件元数据，一文件一策略|
|`application_id`|`uuid`|否|—|文件授权边界|
|`origin_generation_id`|`uuid`|是|—|成功产出的来源受理号，上传文件留空|
|`access_mode`|`text`|否|`'owner'::text`|仅本人控制台或允许所属应用调用|
|`state`|`text`|否|`'checking'::text`|校验、可用、隔离、清理中或已清理|
|`object_version`|`text`|是|—|启用对象版本管理时固定的版本号|
|`expires_at`|`timestamptz`|是|—|停止新访问的绝对时间，空表示无自动过期|
|`deleted_at`|`timestamptz`|是|—|对象存储确认删除时间|
|`created_at`|`timestamptz`|否|`now()`|策略创建时间|

- **主键** `PRIMARY KEY (file_id)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id)` · `FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE` · `FOREIGN KEY (origin_generation_id) REFERENCES open_generations(id)`
- **检查** `CHECK ((access_mode = ANY (ARRAY['owner'::text, 'application'::text])))` · `CHECK ((((state = 'deleted'::text) = (deleted_at IS NOT NULL)) AND ((deleted_at IS NULL) OR (deleted_at >= created_at))))` · `CHECK (isfinite(deleted_at))` · `CHECK (isfinite(expires_at))` · `CHECK ((btrim(object_version) <> ''::text))` · `CHECK ((state = ANY (ARRAY['checking'::text, 'ready'::text, 'quarantined'::text, 'deleting'::text, 'deleted'::text])))`
- **索引** `CREATE INDEX files_by_app ON file_policies USING btree (application_id, created_at DESC, file_id DESC)`
- **索引** `CREATE INDEX files_by_origin ON file_policies USING btree (origin_generation_id) WHERE (origin_generation_id IS NOT NULL)`
- **索引** `CREATE INDEX files_expiry ON file_policies USING btree (expires_at, file_id) WHERE ((expires_at IS NOT NULL) AND (state <> 'deleted'::text))`

### request_files

**请求文件关联** · `hs_mm` · P2。按槽位挂接文件及序号。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`request_id`|`uuid`|否|—|已受理的请求号|
|`direction`|`text`|否|—|输入或产出|
|`role`|`text`|否|—|对应该请求发布能力的语义槽位|
|`ordinal`|`integer`|否|—|同一槽位内从 1 开始的文件顺序|
|`file_id`|`bigint`|否|—|已校验应用归属的文件|

- **主键** `PRIMARY KEY (request_id, direction, role, ordinal)`
- **外键** `FOREIGN KEY (file_id) REFERENCES file_policies(file_id) ON DELETE CASCADE` · `FOREIGN KEY (request_id) REFERENCES requests(id)`
- **检查** `CHECK ((direction = ANY (ARRAY['in'::text, 'out'::text])))` · `CHECK ((ordinal > 0))` · `CHECK ((role <> ''::text))`
- **索引** `CREATE INDEX requests_by_file ON request_files USING btree (file_id, request_id)`

### task_control

**异步执行权** · `hs_mm` · P2。按租约、下一步及超时阈值协调恢复。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`task_id`|`bigint`|否|—|生成任务内部主键，必须有同一任务的预留|
|`step`|`text`|否|`'submit'::text`|下一步，复核与完成不自动领取|
|`retry_count`|`integer`|否|`0`|累计异常重试数，正常轮询不计|
|`max_retries`|`integer`|否|`3`|可自动重试的次数上限|
|`next_run_at`|`timestamptz`|是|`clock_timestamp()`|无租约的待执行时间|
|`deadline_at`|`timestamptz`|否|—|超时转核查，禁止据此解冻|
|`lease_token`|`uuid`|是|—|当前执行权凭证，过期或回写后失效|
|`lease_until`|`timestamptz`|是|—|本次租约截止时间|
|`last_error`|`varchar(64)`|是|—|上次异常的安全分类|

- **主键** `PRIMARY KEY (task_id)`
- **外键** `FOREIGN KEY (task_id) REFERENCES generate_tasks(id)` · `FOREIGN KEY (task_id) REFERENCES reservations(task_id)`
- **检查** `CHECK ((retry_count <= max_retries))` · `CHECK (((lease_token IS NULL) = (lease_until IS NULL)))` · `CHECK (((lease_until <= deadline_at) AND (next_run_at <= deadline_at)))` · `CHECK ((num_nonnulls(next_run_at, lease_token) =
CASE
    WHEN (step = ANY (ARRAY['review'::text, 'done'::text])) THEN 0
    ELSE 1
END))` · `CHECK (isfinite(deadline_at))` · `CHECK (((last_error)::text ~ '^[a-z][a-z0-9_]*$'::text))` · `CHECK ((max_retries >= 0))` · `CHECK ((retry_count >= 0))` · `CHECK ((step = ANY (ARRAY['submit'::text, 'poll'::text, 'reconcile'::text, 'store'::text, 'review'::text, 'done'::text])))`
- **索引** `CREATE INDEX task_due ON task_control USING btree (next_run_at, task_id) WHERE (next_run_at IS NOT NULL)`
- **索引** `CREATE INDEX task_expired ON task_control USING btree (lease_until, task_id) WHERE (lease_until IS NOT NULL)`
- **索引** `CREATE INDEX task_review ON task_control USING btree (deadline_at, task_id) WHERE (step = 'review'::text)`

## 系统与通知

### system_configs

**系统配置** · `hidata_common` · 沿用。保留现行定价、限流、权限等配置键。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|配置项编号|
|`config_key`|`varchar(100)`|否|—|唯一配置键，如凭据族权限和推理额度键|
|`config_value`|`jsonb`|否|ORM `dict()`|按配置键校验的结构化配置值|
|`description`|`text`|是|—|配置说明|
|`is_public`|`boolean`|否|ORM `False`|是否可公开读取，权限和额度策略必须私有|
|`status`|`smallint`|否|ORM `1`|配置启用状态|
|`created_at`|`timestamptz`|否|ORM `创建时间`|配置创建时间|
|`updated_at`|`timestamptz`|否|ORM `保存时间`|配置最后修改时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (config_key)`
- **索引** `CREATE INDEX system_configs_config_key_17b27b20_like ON system_configs USING btree (config_key varchar_pattern_ops)`

### operation_logs

**管理员操作日志** · `hidata_common` · 沿用。记录后台操作主体、结果与资源。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|操作记录编号|
|`user_id`|`bigint`|是|—|操作人用户编号，允许系统操作或历史账号缺失|
|`username`|`varchar(100)`|是|—|操作时记录的用户名|
|`action`|`varchar(100)`|否|—|后台操作代码|
|`resource_type`|`varchar(100)`|是|—|操作对象类型|
|`resource_id`|`varchar(100)`|是|—|操作对象的业务标识|
|`description`|`text`|是|—|操作内容摘要|
|`request_method`|`varchar(20)`|是|—|请求的 HTTP 方法|
|`request_path`|`text`|是|—|操作对应的请求路径|
|`ip_address`|`varchar(64)`|是|—|来源 IP 文本|
|`user_agent`|`text`|是|—|请求客户端标识|
|`status`|`varchar(20)`|否|ORM `'success'`|操作结果状态|
|`error_message`|`text`|是|—|失败原因，写入前需脱敏|
|`metadata`|`jsonb`|否|ORM `dict()`|审计上下文与变更摘要|
|`created_at`|`timestamptz`|否|ORM `创建时间`|操作记录生成时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (user_id) REFERENCES users(id) DEFERRABLE INITIALLY DEFERRED`
- **索引** `CREATE INDEX operation_logs_user_id_81c5cda2 ON operation_logs USING btree (user_id)`

### audit_events

**系统审计与渠道事件** · `hs_mm` · P0。追加记录变更、故障及其主体。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY ALWAYS|审计事件序号|
|`actor_id`|`bigint`|是|—|操作人，系统执行可为空|
|`source`|`text`|否|—|API、worker、管理端等来源|
|`event`|`text`|否|—|上下架、改价、登录、故障、轮换等动作|
|`object_type`|`text`|否|—|被操作对象类别|
|`object_id`|`text`|否|—|对象主键的文本表示|
|`channel_id`|`bigint`|是|—|可检索的故障或变更渠道|
|`error_code`|`text`|是|—|安全错误分类|
|`changes`|`jsonb`|否|`'{}'::jsonb`|脱敏变更差异、旧新版本号|
|`occurred_at`|`timestamptz`|否|`now()`|事件时间|

- **主键** `PRIMARY KEY (id)`
- **外键** `FOREIGN KEY (actor_id) REFERENCES users(id)` · `FOREIGN KEY (channel_id) REFERENCES channels(id)`
- **检查** `CHECK ((jsonb_typeof(changes) = 'object'::text))`
- **索引** `CREATE INDEX audit_object ON audit_events USING btree (object_type, object_id, occurred_at DESC)`
- **索引** `CREATE INDEX channel_faults ON audit_events USING btree (channel_id, occurred_at DESC) WHERE (channel_id IS NOT NULL)`

### open_webhook_configs

**应用回调版本** · `hidata_common` · 沿用。固定通知目的地和加密签名密钥。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`bigint`|否|IDENTITY BY DEFAULT|回调配置版本记录编号|
|`application_id`|`uuid`|否|—|回调所属应用|
|`version`|`integer`|否|—|同一应用内递增的配置版本|
|`url`|`varchar(2048)`|否|—|经校验的客户 HTTPS 回调地址|
|`enabled`|`boolean`|否|—|该版本是否启用通知|
|`encrypted_key`|`text`|否|—|回调签名密钥的加密密文|
|`updated_at`|`timestamptz`|否|ORM `now()`|该配置版本写入时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (application_id, version)`
- **外键** `FOREIGN KEY (application_id) REFERENCES open_applications(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((version >= 0))`
- **索引** `CREATE INDEX open_webhook_configs_application_id_e02c5006 ON open_webhook_configs USING btree (application_id)`

### open_webhook_deliveries

**应用回调事件** · `hidata_common` · 沿用。每一受理链接管理一条投递状态。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`id`|`uuid`|否|ORM `uuid4()`|客户端可用于去重的回调事件 UUID|
|`generation_id`|`uuid`|否|—|预留该终态通知的受理记录，一次受理至多一项|
|`config_id`|`bigint`|否|—|受理时绑定的配置版本|
|`status`|`varchar(16)`|否|ORM `'awaiting'`|排队、发送、重试或终态标记|
|`event_type`|`varchar(32)`|否|ORM `''`|任务终态对应的事件类型|
|`payload`|`text`|否|ORM `''`|用于签名和重发的序列化通知正文|
|`attempts`|`integer`|否|ORM `0`|累计发送尝试次数|
|`cycle_attempts`|`integer`|否|ORM `0`|本轮自动重试周期内的尝试次数|
|`manual_retries`|`integer`|否|ORM `0`|用户手工发起重试的次数|
|`next_attempt_at`|`timestamptz`|是|—|下次可投递的最早时间|
|`lease_token`|`uuid`|是|—|当前投递租约的标识，防止旧执行者回写|
|`lease_until`|`timestamptz`|是|—|当前投递租约到期时间|
|`http_status`|`smallint`|是|—|最近一次投递的 HTTP 响应码|
|`last_error`|`varchar(64)`|否|ORM `''`|最近一次投递失败的错误代码|
|`created_at`|`timestamptz`|否|ORM `now()`|预留通知记录的时间|
|`delivered_at`|`timestamptz`|是|—|投递成功时间|

- **主键** `PRIMARY KEY (id)`
- **唯一** `UNIQUE (generation_id)`
- **外键** `FOREIGN KEY (config_id) REFERENCES open_webhook_configs(id) DEFERRABLE INITIALLY DEFERRED` · `FOREIGN KEY (generation_id) REFERENCES open_generations(id) DEFERRABLE INITIALLY DEFERRED`
- **检查** `CHECK ((attempts >= 0))` · `CHECK ((cycle_attempts >= 0))` · `CHECK ((http_status >= 0))` · `CHECK ((manual_retries >= 0))`
- **索引** `CREATE INDEX ix_open_hook_due ON open_webhook_deliveries USING btree (status, next_attempt_at)`
- **索引** `CREATE INDEX ix_open_hook_lease ON open_webhook_deliveries USING btree (status, lease_until)`
- **索引** `CREATE INDEX open_webhook_deliveries_config_id_6de6d0fa ON open_webhook_deliveries USING btree (config_id)`

### delivery_attempts

**逐次对外投递** · `hs_mm` · P2。按租约记录应用级及逐任务回调尝试。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`lease_token`|`uuid`|否|—|本次外发领取的唯一执行令牌|
|`delivery_id`|`uuid`|是|—|应用 Webhook 事件号|
|`generation_id`|`uuid`|是|—|逐任务回调所属受理号，与应用事件二选一|
|`event_type`|`varchar(64)`|否|—|通知事件或逐任务状态|
|`attempt_no`|`integer`|否|—|应用事件累计尝试号或逐任务同状态尝试号|
|`started_at`|`timestamptz`|否|`clock_timestamp()`|本次投递开始时间|
|`finished_at`|`timestamptz`|是|—|投递结束或失联确认时间|
|`http_status`|`smallint`|是|—|客户端返回的 HTTP 状态码|
|`error_code`|`varchar(64)`|是|—|网络、签名、HTTP 或执行中断错误|

- **主键** `PRIMARY KEY (lease_token)`
- **外键** `FOREIGN KEY (delivery_id) REFERENCES open_webhook_deliveries(id)` · `FOREIGN KEY (generation_id) REFERENCES open_generations(id)`
- **检查** `CHECK ((attempt_no > 0))` · `CHECK ((num_nonnulls(delivery_id, generation_id) = 1))` · `CHECK ((finished_at >= started_at))` · `CHECK (
CASE
    WHEN (finished_at IS NULL) THEN ((http_status IS NULL) AND (error_code IS NULL))
    ELSE ((error_code IS NULL) = COALESCE(((http_status >= 200) AND (http_status <= 299)), false))
END)` · `CHECK (((error_code)::text ~ '^[a-z][a-z0-9_]*$'::text))` · `CHECK ((btrim((event_type)::text) <> ''::text))` · `CHECK (((http_status >= 100) AND (http_status <= 599)))`
- **索引** `CREATE INDEX delivery_unfinished ON delivery_attempts USING btree (started_at) WHERE (finished_at IS NULL)`
- **索引** `CREATE UNIQUE INDEX task_callback_no ON delivery_attempts USING btree (generation_id, event_type, attempt_no) WHERE (generation_id IS NOT NULL)`
- **索引** `CREATE UNIQUE INDEX webhook_attempt_no ON delivery_attempts USING btree (delivery_id, attempt_no) WHERE (delivery_id IS NOT NULL)`

### callback_inbox

**上游通知收件箱** · `hs_mm` · P2。按渠道、供应商任务和事件去重。

|字段|PostgreSQL 类型|NULL|默认或生成方式|用途|
|---|---|---|---|---|
|`channel_id`|`bigint`|否|—|验签使用的渠道修订|
|`upstream_id`|`varchar(255)`|否|—|供应商作业号|
|`event_id`|`varchar(255)`|否|—|作业内稳定事件号，缺失时用规范化事件摘要|
|`attempt_id`|`bigint`|是|—|核实渠道与上游作业号后绑定的尝试|
|`event_type`|`text`|否|—|适配器规范化的通知种类|
|`body_digest`|`bytea`|否|—|核心业务载荷的 SHA-256 摘要|
|`evidence_key`|`text`|是|—|不可回查时的私有加密回执对象键|
|`state`|`text`|否|`'pending'::text`|等待匹配、已处理、忽略或人工核查|
|`received_at`|`timestamptz`|否|`clock_timestamp()`|验签接收时间|
|`processed_at`|`timestamptz`|是|—|处理或转人工时间|

- **主键** `PRIMARY KEY (channel_id, upstream_id, event_id)`
- **外键** `FOREIGN KEY (attempt_id, channel_id) REFERENCES attempts(id, channel_id)` · `FOREIGN KEY (channel_id) REFERENCES channels(id)`
- **检查** `CHECK ((octet_length(body_digest) = 32))` · `CHECK ((((state = 'pending'::text) = (processed_at IS NULL)) AND (processed_at >= received_at)))` · `CHECK (((state <> 'applied'::text) OR (attempt_id IS NOT NULL)))` · `CHECK ((btrim((event_id)::text) <> ''::text))` · `CHECK ((event_type = ANY (ARRAY['progress'::text, 'succeeded'::text, 'failed'::text, 'cancelled'::text])))` · `CHECK (((evidence_key !~ '://&#124;[?#]'::text) AND (btrim(evidence_key) <> ''::text)))` · `CHECK ((state = ANY (ARRAY['pending'::text, 'applied'::text, 'ignored'::text, 'review'::text])))` · `CHECK ((btrim((upstream_id)::text) <> ''::text))`
- **索引** `CREATE INDEX callback_history ON callback_inbox USING btree (attempt_id, received_at) WHERE (attempt_id IS NOT NULL)`
- **索引** `CREATE INDEX callback_pending ON callback_inbox USING btree (received_at) WHERE (state = 'pending'::text)`
- **索引** `CREATE UNIQUE INDEX callback_terminal ON callback_inbox USING btree (attempt_id) WHERE ((state = 'applied'::text) AND (event_type <> 'progress'::text))`
