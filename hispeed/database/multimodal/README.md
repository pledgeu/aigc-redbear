# HiSpeed 多模态网关数据库设计与优化

> **当前版本**　[多模态事务登记与枭毅实单](../../deploy/releases/20261216-seedance-full/README.md)已上线。148 个模型、276 个配置使用 [native_tx_v1](native/README.md) 登记请求、预留和结算。原 GT 执行及钱包写入保留，避免重复派发和扣款。[受限核查视图](production/README.md)区分历史订单、原生登记和专用执行器。分档工具已安装，试用执行器仍关闭。

> **前序验收**　[视频实单与四档灰度测试](../../deploy/releases/20261216-mm-ramp/README.md)包括[超时复核与退款](recovery/README.md)、[视频回调](video/README.md)、[双通道与名单控制](rollout/README.md)和[多用户对账](load/README.md)。

> **生产进度**　广州独立站已于 2026-12-16 完成[索引和 P0 至 P2 结构上线](../../deploy/releases/20261216-mm-db/README.md)、[副本演练](../../deploy/releases/20261216-mm-trial/README.md)及[生产账号拆分和内部图音验收](../../deploy/releases/20261216-mm-canary/README.md)。生产运行身份继续生效。新计费与执行器仅处理了两笔实单和一次派发前失败，本批已关闭。客户沿用原结算。下一批须重新核准账号、供应商、价格、上限和切换范围。

**结论**　继续使用独立站的 PostgreSQL 16、Django ORM 和整数积分钱包。在同一个库的 `hs_mm` schema 中补上多模态能力、路由、计价、资金事件和可核对的用量。优先评估两条已有查询的独立索引。原 GT 任务号、应用幂等键、余额与订单继续有效。

交付日期 2026-12-16。下文保留设计时的基线和临时库验证范围。[分阶段验证、实测结果与接入限制](STAGES.md) 提供复验命令。[运行授权](canary/access/README.md) 和 [内部价目与准入](canary/pricing/README.md) 单独维护。**不可把 `00_baseline.sql` 当作站点初始化，也不可对已有库按文件名批量执行。** 只复验 SQL 时可用第 6 节命令。

[3 表清单](TABLES.md) · [4 数据字典](DICTIONARY.md) · [5 ER 图](ER.md) · [资金事务与核账](finance/README.md) · [索引与回退](optimization/README.md) · [验证与发布边界](VERIFICATION.md)

## 1. 项目现状分析

### 1.1 范围和基线

本模块适用于独立模型平台的数据库结构。

- [依赖](../../applications/hidata_backend/hidata_common_backend/requirements.txt) 与 [Compose](../../compose.yaml) 显示 Python 3.12 环境、FastAPI、Django 5.2.20、psycopg 3、PostgreSQL 16、Redis 7 和 Celery。业务 API、管理 API、AIEND、生成、维护与 Webhook 进程各自运行。生产媒体存 OSS，本地支持私有媒体目录。
- [数据库设置](../../applications/hidata_backend/hidata_common_backend/src/config/settings.py#L358) 使用 UTC，依次搜索 `hidata_common,hidata_ai,public`。[bootstrap](../../scripts/bootstrap.py#L38) 动态加载模型，调用 Django schema_editor 建空库，以 `public.hispeed_schema_version=1` 标记。它没有自动给已初始化实例应用本目录 SQL。注册模型共 45 张，本设计沿用其中 33 张。展示项目、邀请、专用人像等外围表保持原状。历史升级文件含独立建库时未必存在的约束，现场以目录核查为准。
- [入口与外部契约](../../README.md) 包括原生报价、生成、任务查询、文件、方舟任务与兼容 SDK。旧代码另有文本入口，本次没有为其建立能力、费率、索引专用字段或迁移流程。文本仅作提示、条件、字幕、转写或理解结果。

### 1.2 关键发现及对应决定

|现场证据|已有保障和缺口|设计决定|
|---|---|---|
|[账号](../../applications/hidata_backend/hidata_common_backend/src/service/users_service.py#L53) · [管理员](../../applications/hidata_backend/hidata_common_backend/src/utils/admin_access.py#L5)|注册可获得免费订阅、默认应用和零余额钱包。后台仍有角色与账号白名单|复用用户、会话、登录保护和权限点。新角色授权取现有权限交集，协作者不得改变付款人|
|[Key 签发](../../applications/hidata_backend/hidata_common_backend/src/service/open_platform_service.py#L131) · [家族权限](../../applications/hidata_backend/hidata_common_backend/src/service/open_inference_access.py#L47) · [准入](../../applications/hidata_backend/hidata_common_backend/src/service/open_inference_admission.py#L78)|已有摘要、家族预算、模型范围和组织限流。有效期、网段和按日调用额度缺少独立记录|轮换沿用家族，增加单钥到期和可核查的家族规则。旧配置继续生效|
|[模型](../../applications/hidata_backend/hidata_common_backend/src/model/ai_model.py#L31) · [协议](../../applications/hidata_backend/hidata_common_backend/src/schema/open_platform_schema.py#L12) · [版本](../../applications/hidata_backend/hidata_common_backend/src/service/open_inference_registry.py#L19)|单 provider_id 加两组模态 JSON 无法区分“必须同时输入”和“二选一”。现有任务类型是固定集合|稳定发布 ID 下按版本拆能力和输入输出组合。ASR、实时交互等仍需另行实现协议适配|
|[执行器](../../applications/hidata_backend/hidata_common_backend/src/service/generation_service.py#L2522) · [Seedance 受理判定](../../applications/hidata_aiend/src/provider/osprey/seedance25.py#L40)|已发布路由有专门约束。明确拒绝和提交结果未知后果不同|保留原适配器判定。每次提交一条尝试，已受理后始终查原渠道|
|[提交](../../applications/hidata_backend/hidata_common_backend/src/service/open_platform_service.py#L386) · [Key 用量](../../applications/hidata_backend/hidata_common_backend/src/service/open_key_budget.py#L56)|应用内摘要唯一，先占位、再绑定 GT、提交后派发。预算按历史快照精确累计|业务请求、HTTP 传输和供应商尝试分别计数。旧任务继续走旧账|
|[定价](../../applications/hidata_backend/hidata_common_backend/src/service/open_platform_pricing.py#L36) · [冻结](../../applications/hidata_backend/hidata_common_backend/src/service/generation_points.py#L38) · [积分批次](../../applications/hidata_backend/hidata_common_backend/src/service/membership_points_service.py#L35)|已支持成本乘倍率、预扣、退差和失败解冻。冻结流水 metadata 会更改，单靠可用余额变化看不到全部冻结转移|保留原积分真值、先到期先扣和逆序退回规则。追加冻结与可用双变动事件|
|[用量看板](../../applications/hidata_backend/hidata_common_backend/src/service/open_dashboard_service.py#L18) · [文件](../../applications/hidata_backend/hidata_common_backend/src/service/open_platform_files.py#L106) · [回调](../../applications/hidata_backend/hidata_common_backend/src/service/open_webhook_service.py#L168)|看板按受理链接聚合。输入可来自应用上传或同应用成功产出。已有回调配置版本和租约|补齐按件用量、生命周期、入站收件箱和逐次外发记录，保留既有授权路径|

### 1.3 已确认和待定决策

已确认 PostgreSQL、整数积分、不透支、按整单取整，仅交付 SQL、验证和回退方案。以下业务口径是本稿的假设，启用前由业务方确认。

|待确认问题|本稿默认值与影响|
|---|---|
|谁承担团队调用费，等级从何而来？|应用 owner 承担，订阅套餐作为价格等级。无专价走基准价。现有 [并发等级](../../applications/hidata_backend/hidata_common_backend/src/service/open_platform_operations.py#L81) 继续控制容量，不自动打折。若要按青铜、白银等定价，须先确定与套餐的优先级及映射|
|如何取整和处理超报价？|沿用商业代码，人民币销售金额合计除以每分面值，最后向上取整。用户收费封顶于已确认报价，报价高于 max_points 则受理前拒绝，差额由平台承担|
|实时流和部分交付怎样收费？|首版只接受有时长或金额上界的会话，一单一次清算。长流拆成各自有幂等键和授权上限的计费窗口。部分成功不按猜测扣费，无法判定交付时转人工复核|
|何时退款和重投？|确认失败才解冻。已扣后只提供一次经授权的全退。提交结果未知时保持冻结，先回查。过期提醒默认 24 小时，不能直接当失败|
|哪些时区、保留期和凭证？|UTC 存储、分区和额度日界。面板继续按用户时区查询。留存期、对象删除、审计归档、汇率来源与声纹授权需另定，脚本不自动删除数据|

## 2. 数据库整体架构

### 2.1 一次付费调用的边界

|边界|唯一依据|读写责任|
|---|---|---|
|身份及访问|users → open_applications → open_api_keys|Key 代表应用，对应家族额度。签发者、登录操作者、钱包所有者分开记录|
|发布及执行|publication_id + version → capability → route|价格、模态与端口锁定发布版本。提供商的账号、端点、模型和渠道修订由适配器选择|
|业务受理|application_id + idempotency_digest|open_generations 保留请求哈希、受理快照和任务绑定。新 requests 沿用该 UUID。无 GT 的观测行不能调用资金函数|
|上游执行|request_id + attempt_no|一次提交对应一个 attempt，轮询复用。拒绝以外的尝试最多一个。长任务用 task_control 管执行权|
|计量及结算|request_id + 原始受理时间 + 件号或行号|按件记录实际输入输出，按计价档累计数量。销售独立于采购，供应商账单核验后记录实际成本|
|账户及审计|user_point_accounts.user_id、reservation_events(request_id,action)|钱包是余额真值，GT 保留旧版实收字段。reservation_events 保存每次资金变动，daily_usage 可重建|
|文件与通知|应用、文件、来源请求及回调租约|对象本体留在私有存储。入站验签后去重，出站事件和每次尝试分别记录|

保留现有 JavaScript 存储键、API 路径、Bearer 认证、`GT…` 字符串任务号、`asset://` 引用和 OSS 键。内部 `generate_tasks.id` 是 bigint，`generate_tasks.task_id` 才是客户任务号，`open_generations.task_id` 指向前者。Celery ID 仅用于追踪。独立站应用不修改全局 search_path，后续 Django 可按现有带 schema 的表名方式映射，先用 unmanaged 模型或参数化 SQL 封装，建表由版本脚本负责。所有跨表资金动作使用同一连接上的 `transaction.atomic()`。

### 2.2 多模态能力如何表达

一个能力配置表示一组可同时成立的输入、输出和执行方式，组内所有必需槽位都要满足。多个配置表示可选组合。比如“图片或视频”拆为两个 profile，“图片加视频”同组各一行。必需媒体最小数量为 1，可选为 0。仅提供辅助文本并输出文本的配置无法启用。参数 JSON 保留长尾约束，如允许的比例、采样率和编码格式，角色、数量、方向、价格、上游任务号和结算状态都用类型列。

|分类与操作示例|输入 → 输出|计量或约束|
|---|---|---|
|图像生成、编辑、增强、超分、风格转换、去背景|提示或原图、参考图及可选蒙版 → 一至多张图|逐张宽高、分辨率、质量档、像素数、输入输出张数和处理次数|
|图像理解、识别|图像和可选问题 → 标签、文本或标注图|输入图片与操作次数，标签不换算文本用量|
|语音识别、语音理解、音频理解、音频翻译|语音或音频、可选目标语言 → 转写、摘要、翻译或译音|按输入或输出毫秒，原生音频 Token 仅采信有依据的供应商数据|
|语音合成、音频生成、语音转换、语音克隆|合成文本、参考音频或原声 → 语音、音乐|合成字符口径、音频输出时长和处理次数。克隆要有授权依据和独立保留策略|
|视频生成、编辑、视频转视频、扩展|提示、首尾帧、参考音轨或源视频 → 视频、可选音轨和尾帧|区分源时长、生成时长及封装时长，按实际帧、尺寸、档位和处理次数取量|
|视频理解、摘要、分析、人物与场景识别|视频和可选问题 → 说明、标签或关键帧|按输入时长、处理帧和任务数，人物相关结果单独控制访问|
|多模态理解与生成|图文、音文、视频加文本，或图像加音频加视频 → 文本、图、音频或视频组合|按组合校验输入件数，按方向逐种计量。一次 HTTP 重放不增加销量|
|实时语音、实时多模态交互|分段音频或音视频流、可选提示 → 流式语音、字幕或媒体|stream 能力采用已确认累计量，按窗口结算。传输分片不逐包入账|

### 2.3 计价规则与成本边界

- `meters` 已带 19 个可用计量码。只需新增计量单位时登记单位、来源与取量契约。新增媒体类型还需补适配器、专用测量列、验证函数与分区维护清单。默认没有文本 Token 价目。
- 价目由能力、销售或采购、套餐或路由、生效起点唯一确定。按 `[本版起点, 下一版起点)` 选择已封版记录。套餐专价优先，查到明确停用的最新版本则拒绝。采购按渠道映射取价。改价和回滚均新增版本，禁止追溯修改。应用发布时还应拒绝倒填生效时间。
- 每条 `rates` 对应计量码和确定的规格档。例如 `image.out / 1024x1024.hd`、`video.generated_ms / 720p.audio`。适配器从已批准参数和实测规格确定唯一档，禁止信任客户上传的价格或任意执行 JSON 表达式。一个 meter 的 required 表示该维度至少要一条最终数量，多个可选档不能重复覆盖同一件。
- 精确行金额为 `ceil(quantity / step) × unit_price`。按实际秒连续计费可用 step=1、以毫秒单价计，按开始的每分钟用 step=60000。图像长宽作为规格选择或计算像素，避免重复叠加互斥档。销售可用多维行合计，或以成功尝试的实扣原币金额乘锁定汇率和销售倍率，二者互斥。真实回执缺失时倍率模式暂停清算。
- `cost_receipts` 每尝试一条已核验成本，凭证键使用“账号主键/稳定账单行标识”。币种与采购版本一致。拒绝、失败的上游也可能收费，按各自回执记采购，不将多次尝试转嫁给客户。缺实付凭证保留未知，报价和采购规则计算的值单列为估算。原 provider_balance_calls 用作任务对账投影，避免与新回执相加两次。

## 3. 数据表清单

[70 张表的中文名、模块、阶段、职责和主要关联](TABLES.md)。含现有 33 张、P0 新增 17 张、P1 新增 15 张、P2 新增 5 张。另有独立站版本标记和两个视图。月子分区不计入逻辑表数。

## 4. 数据表详细设计

[数据字典](DICTIONARY.md) 覆盖 631 列。逐表列出类型、是否允许 NULL、数据库或 ORM 默认值、用途、主外键、唯一条件、CHECK 和附加索引。约束与默认表达式取自隔离 PG16 的实际目录。触发器承担的跨行规则见 SQL 与第 7 节。

## 5. ER 图

[按业务拆分的 16 张 Mermaid ER 图](ER.md) 包含权限、Key、模型、渠道、计费、钱包、请求与用量、文件、异步、回调和审计。实线表示物理外键，虚线标识查询或业务关联。

## 6. PostgreSQL DDL

在 `hispeed/` 目录执行下列隔离复验。只需要项目 Python 环境和本机 PostgreSQL 服务端工具。命令自动建临时集群、只监听私有 Unix socket，使用合成数据，结束后停止并清理。可将路径换为本机的 PG17 bin 目录。没有 DSN 参数，不依赖站点配置。

```sh
.venv/bin/python database/multimodal/verify.py --bindir /opt/homebrew/opt/postgresql@16/bin --full
```

### 6.1 脚本顺序

|顺序|脚本|用途和限制|
|---|---|---|
|实验库专用|[00_baseline.sql](00_baseline.sql)|按 Django 导出的 33 张原表、原索引和 v1 标记。只接受空的 hsmm_lab_*。不会建站、签发账号或导入私有目录|
|安装前|[05_preflight.sql](05_preflight.sql)|只读比对 33 张表的列名、类型与可空性、关键约束定义和唯一索引谓词，列出可选汇总与影子流水。任何漂移单独审查|
|P0|[10_catalog.sql](10_catalog.sql)|独立 schema、角色和家族规则、key_permits 授权检查、媒体能力、版本封存、渠道、审计。重名直接停止|
|P1.1|[20_metering.sql](20_metering.sql)|精确数值域、计量码、费率、请求、尝试和采购实扣|
|P1.2|[21_facts.sql](21_facts.sql)|按月日志、输入输出、三种媒体事实、计费行和金额视图|
|P1.3|[22_admission.sql](22_admission.sql)|受理时复查 P0 权限、家族额度和加权选路|
|P1.4|[finance/30_wallet.sql](finance/30_wallet.sql)|预留、事件、行锁、预算、积分批次和提交时核对|
|P1.5|[31_settlement.sql](31_settlement.sql)|尝试资金门禁、用量真实性检查、整单清算、请求报表和日重算|
|P2|[40_async.sql](40_async.sql)|文件生命周期、异步租约、供应商通知与对客投递|
|可选且独立|[optimization/README.md](optimization/README.md)|现有查询的两条并发索引，可逐条安装和回退，不依赖新表|

P0 至 P2 的每个 SQL 文件各用一个事务，使用 `psql -X -v ON_ERROR_STOP=1` 逐文件运行。P0 起就有新表引用原表的外键，涉及锁等待及后续删除约束。每次部署须按实际库预检。业务库跳过 00、全部 fixture、tests 和验证脚本。索引使用独立会话，禁止用外层事务包住并发建索引。后续发布应记录每个脚本 SHA-256、执行者和迁移状态，不修改原 v1 标记来冒充已切换。

### 6.2 访问控制与密钥边界

DDL 没有创建生产账号或授予业务进程访问权，函数采用调用者权限，`hs_mm` 不对 PUBLIC 开放。建议由独立迁移所有者持有对象，网关只能访问授权所需的读取接口，执行器按渠道获取短期凭据，报表只读脱敏视图。仅受信记账进程可写钱包、预留和流水。若需要数据库强制限定到少数函数，另行部署经审计的最小权限封装，当前调用者权限函数并不能单独隔离表写入。

上游 Key 只能保存带版本的外部 secret_ref，或保存应用侧信封加密后的密文及主密钥版本，两种方式互斥。密钥本体与解密主密钥分离。建议将渠道修订绑定到认证附加数据，轮换新建修订、排空旧任务再撤旧授权。数据库只能验证字段组合，不能判断字节是否为真密文。客户 Key 只做摘要比对。日志、审计和 URL 均排除密钥、原始提示词、可复用签名、Base64 和用户音视频。上游端点与回调执行前仍需在网络层校验 HTTPS、解析结果、出站目的地与重定向。参见 [OWASP 密钥管理指南](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html)。

## 7. 核心业务数据流

### 7.1 注册、Key 和额度

1. 站点先验证邮箱或手机号，创建 users、profile、订阅、积分账户与默认应用。认证身份与联系邮箱分离。auth_sessions 可轮换和撤销，登录成功与失败留下脱敏审计。管理员权限必须同时满足启用、白名单、管理角色与权限点。
2. 锁 owner，创建或复用预算家族，按原协议生成 256 位随机密钥，前缀用于展示，只落 SHA-256 摘要，完整值仅返回一次。按需要插入 key_validity、key_policies、key_models 和 CIDR 网段。轮换停用原 Key，保留预算家族、权限与历史总额。
3. 请求先验原始 Bearer、应用、用户、旧 scope 和模型可见性，再按规范发布 ID 调用 `key_permits`。读、重放、签名链接兑现和下载都要复查。来源 IP 从可信代理链解析，在同一事务用参数化 `set_config('hs_mm.client_ip', $1, true)` 传入，连接池不能跨请求继承。启用白名单但列表为空时拒绝。无新策略的旧 Key 保留原有约束。
4. 争用应用幂等键。相同请求哈希返回原任务，不重新预扣或消耗提交额度。不同内容返回 409。原协议无键时生成随机摘要，付费 SDK 必须保留原键与请求体才能安全重试。新受理才检查账号、组织、供应商、模型、家族并发和额度。限额失败整笔回滚，在事务外写失败的 HTTP 日志。只安装触发器无法覆盖已有读取和回放路径。

### 7.2 图片、音频、视频和混合任务

|情景|从请求到交付的处理路径|
|---|---|
|图片生成|沿用 `POST /api/open/v1/quotes` 及 `/generations`。先确认尺寸、质量、参考图与 max_points，再锁发布和价格、建立 GT、预留。成功输出两张图时写两条 image_usage，按各自规格归档计费。保存输出文件、实扣及事件，提交后再允许下载|
|音频处理|ASR 以音频为必需输入，文本转写作为输出。预检实际长度，61,000 ms 按每 60,000 ms 一个采购块计为两块。TTS 按供应商约定的 Unicode 字符、时长或真实原生计量收费。没有上游音频 Token 时保留 NULL，不用文本或时长反推。新增操作需先扩展适配器|
|视频生成|保留 `/api/v3/contents/generations/tasks` 和原生路径的不同默认值。首尾帧、音轨和输入片段分别绑定。自动时长需有可验证的预算上限。轮询用原渠道和上游号。video_usage 记录实际毫秒、计价生成毫秒、分辨率和帧数，独立尾帧走图片明细。URL 过期时用私有对象键重新签发|
|混合与实时|同一能力可含图像、视频、音频、提示和多个输出。io_items 用同单唯一件号关联专属明细。原生计量累计回执按单和规格归并，重放不能再次相加。连接中断先查最终回执和交付水位。首版未实现无限流式授信|

示例计价均为合成值。图像订单两张各 0.061 元，API 调用 0.001 元，共 0.123 元。每分 0.01 元，合计向上取整为 13 分。预留 20 分则退 7 分。采购实扣 0.01 USD，汇率 7，成本 0.07 元。另一个 ASR 套餐采用 1.5 倍实付成本定价，同一成本下销售额 0.105 元，整单 11 分。用 [图像验证](tests/contracts.sql) 和 [音频验证](tests/pricing.sql) 可复算。

### 7.3 渠道路由与故障切换

1. 规范化别名并保留原名。对照 [Seedance 映射](../../applications/hidata_backend/hidata_common_backend/src/service/seedance_public.py#L8)，如储存的是内部 code，先将真实客户 ID 映射到同一 publication。别名不可遮蔽任何正式发布，写入端也需串行校验。Key 授权比较同一个 publication_id。
2. 按能力、套餐、地区、协议、上游限额、报价有效性及健康度过滤。将违反地区、成本上限、合同或已拒绝的候选加入 `pick_route` 的排除集。先比较优先级，再按组内权重抽取，degraded 的有效权重默认降至 10%。无健康记录、熔断、半开或未配置采购价不接普通流量。半开由单独探针恢复，健康采样过期应由维护进程主动摘除。
3. 已预留才能写 attempts。记录渠道修订、上游模型、采购价目、提交幂等号。调用网络前提交本地意图。明确未受理置 rejected，再使用新尝试号切备。响应丢失置 unknown，沿原渠道查单。accepted、succeeded 或已受理后失败均不得自动换道。上游不提供去重或查单时转人工处理，数据库无法保证外部执行恰好一次。
4. 新单停用渠道不等同于使其旧凭据失效。排空期间只沿固定原渠道续查。故障、上下架、改权重与凭据轮换同配置事务追加 audit_events，并保留原 operation_logs。

### 7.4 预留、结算、释放和退款

```mermaid
stateDiagram-v2
    [*] --> held: 报价确认并冻结
    held --> held: 上游未确认，继续核查
    held --> captured: 成功交付并扣费退差
    held --> released: 已确认失败或排队取消
    captured --> refunded: 获批的交付失败全退
    captured --> [*]
    released --> [*]
    refunded --> [*]
```

- **充值**。复用 orders 用户幂等号、支付渠道交易号和同一订单最多一笔成功支付的约束。验签并核对订单、用户、金额和币种后更新订单、入账、记录流水和套餐权益。重复通知核对原交易。新增资金函数不重复发放充值和会员积分。
- **受理事务**。新订单按 READ COMMITTED 锁 owner，核验应用与套餐、发布及价格快照。保留现行会员发放及到期清理。建立新 GT 和链接，写 requests，执行 `apply_wallet(id,'hold')`，写回调占位及待派发状态。令锁定报价为 Q，只有 available ≥ Q 且家族预算允许，才将可用减 Q、冻结加 Q。任一失败整次受理回滚。提交后投递，Broker 中断可扫表恢复。
- **成功事务**。存量任务统一先锁 GT，随后处理执行权、预留、钱包、批次与流水。在已经持有有效租约的短事务内写供应商成功证据、输入输出、计价行与结果，调用 `capture_request(id)`。它核对必需端口、测量完整性、可比计量和费率。计算整单 C，实扣 A=min(Q,C)，冻结减 Q，可用加 Q−A。校验文件原属并绑定可见结果，核销租约，事务内写待通知状态。媒体传输在数据库事务外完成。
- **失败事务**。能确认失败或允许取消时执行 `apply_wallet(id,'release',NULL,原因码)`，冻结退回可用。失联、供应商成功但文件尚待恢复、缺必要成本凭证都保持 held，超时触发核查。清算后确需全退，授权后单独执行 refund，只补回 A。旧审计与成功通知补偿、文件撤权适配前禁用此分支。
- **核账**。同一动作幂等重试返回当前状态，冲突参数拒绝。对已存在任务不得先锁钱包再等 GT。死锁或网络中断时按业务键确认提交结果后重试完整事务。每日比对钱包冻结总额、全部在途 GT、预留事件双变动、旧流水、成本回执和结算差额。详细锁序、批次与查询见 [资金说明](finance/README.md)。

### 7.5 异步任务、回调与文件

- 由 Celery 唤醒，任务下一步由 task_control 提供。领取 `claim_task(task_id,route_id,ttl)` 返回工作类型和令牌。只有 submit 允许联网提交，领取事务已把下一步置为 reconcile。租约丢失后执行者先核对原单。领取后服务需在调用上游前按 GT 执行协议更新 processing 与 started_at，轮询间隔带退避和抖动，普通轮询不计入异常重试。超限进入 review。
- 回调先验签、验时窗，再以渠道、上游号和事件号写 callback_inbox。相同号不同摘要告警。提前通知可先存待匹配行。锁 GT 及对应尝试防止轮询和通知各结算一次。同一尝试仅一个终态事件可 applied。旧令牌调用 `finish_task_step` 报错，整个结果事务回滚。
- 应用级 Webhook 沿用固定配置修订和事件。逐任务回调继承已有 Seedance 方式。每次投递以 lease_token 记一条 delivery_attempts，记录返回状态或脱敏错误。接收方按稳定事件号去重。失败退避、到限人工重放。回调投递失败本身不会触发用户退款。
- 文件上传先签发受限对象键或通过现有 multipart 上传，校验归属、大小、MIME、实际解码与校验和，再标为 ready。仅本人或同应用授权使用。输入可来自原上传或同应用成功产出，复用后者要重新验证模型可见性。下载重新鉴权，再给短期签名或受控流式响应。禁存永久公开链接和临时签名。
- 到期先阻止新引用，检查在途任务、回调重放与保留要求，锁策略后置 deleting。对象存储确认按版本删除后置 deleted。失败可重试。旧 files 的物理删除会级联清理扩展关联，长期审计依赖软删除及另存证据。定期检查无主对象和失效引用，数据库事务不能原子覆盖 OSS。

## 8. 性能及扩展性分析

### 8.1 写入和锁

- 幂等、业务请求和预留保持全局唯一。热点事实按时间分区。这样应用与幂等键可以跨月查重，月表的唯一键则带分区列。数据库原理见 [PostgreSQL 16 声明式分区](https://www.postgresql.org/docs/16/ddl-partitioning.html)。不要将原 open_generations 直接改为按月唯一。
- 请求列表优先用 `(application_id, created_at DESC, id DESC)` 和游标翻页。按模型过滤时单独评估原表的模型历史索引。高频写入的 HTTP 日志与资金事务分离，可经持久队列小批写入。关键业务事件与扣费保持同一事务，不能因为日志异步化而丢失计费证据。
- 同一钱包与同一 owner 的额度检查会串行，这是有意的正确性边界。资金、服务调用和大文件传输分离。按数据库连接总预算限制 API、worker 与报表池，监测行锁等待、事务时长、死锁、连接排队和 WAL。锁行为参考 [PostgreSQL 16 显式锁](https://www.postgresql.org/docs/16/explicit-locking.html)。
- 受理先以旧 GT 和历史快照复算硬额度。大型家族全历史扫描和会员批次扫描可能成为首个瓶颈。只有在验证 [可选 Key 汇总](../optional/key_totals.sql) 的完整性、更新顺序和故障关闭路径后才替换。Redis 可做预限流和健康缓存，不能单独决定资金是否可用。
- 当前价格、积分、汇率均用 bigint 或 numeric，包含非有限数值检查。分步计算用整除及余数，避免浮点和临界舍入误差。上游量纲小于整数单位时改用更小的原始单位。参考 [PostgreSQL 数值类型](https://www.postgresql.org/docs/16/datatype-numeric.html)。

### 8.2 分区、归档和统计

1. `http_logs` 以发生时间为界，`io_items`、三张模态明细与 `bill_lines` 以请求受理时刻为界。六张表按 UTC 自然月建 RANGE，初始上月、本月和未来两个月，共 24 个子表。批处理每月初调用 `hs_mm.prepare_month((date_trunc('month',now() AT TIME ZONE 'UTC') + interval '2 months')::date)`。每日报警检查未来覆盖。无 DEFAULT 分区，缺分区时停止相应写入并修复，不能丢计量后继续清算。
2. 查询带上 `>= 起点 AND < 终点`。跨月回调先从 requests 取回原受理时刻，再写同月用量。对 UTC 以外的月、日视图换算边界后查询，不把 UTC 日桶直接改名为上海自然日。
3. `refresh_day(date)` 使用按日事务锁和覆盖式重算。初次聚合、延迟任务完成和结后退款都重算原受理日。资金日记账使用 reservation_events.recorded_at。看板按具体 Key 和模型聚合，硬预算按家族的旧新 Key 合并。统计前各明细先按请求聚合，避免多图、多音轨、多个尝试造成笛卡尔积。报表查询可走只读副本，支付、限额和状态确认走主库。
4. 到保留期时先确认无在途、待对账、待重放或留存冻结，导出加密归档，保存行数、按币种金额、净积分、范围和校验摘要，并完成抽样恢复。专属明细外键引用 io_items，先摘除三种明细，重定向摘下副本的外键到同月 io_items 子表，再摘 io_items。日志和计费行独立摘除。参见 [事务内回滚演练](tests/archive.sql)。该用例只证明摘除顺序，尚未做对象存储导出和灾备恢复。预留、流水、幂等与任务主键按各自保留规则管理。
5. 容量按 `日业务请求 × 每单平均 HTTP 次数/尝试数/媒体件数/计费行数` 分表估算，再用 `pg_total_relation_size` 在代表性数据上测每行实际占用，额外预留 WAL、备份和索引重建空间。月份过大才按周或日拆。没有生产请求分布，不预设 QPS、节点数或分库阈值。

### 8.3 先做的两项查询优化

隔离 PG16 的一次 10 万任务样本中，模型历史页根节点共享块访问从 247 降至 123，待回调扫描从 1,012 降至 703。两个索引分别约 7.35 MiB 和 1.13 MiB。候选 pending 追回索引的耗时改善不稳定，已剔除。共享块含缓存命中和重复访问，不代表物理磁盘 I/O 或线上延迟。[完整测量与可逆脚本](optimization/README.md) 同时覆盖 PG17。正式评估应同时观察历史页延迟、回调积压、每次写入 WAL、索引膨胀和副本延迟。并发建索引注意事项见 [PostgreSQL CREATE INDEX](https://www.postgresql.org/docs/16/sql-createindex.html)。

## 9. 风险与优化建议

|风险|当前防线|切换前仍需完成|
|---|---|---|
|不同路径双扣或超卖|原 GT、预留、流水业务键唯一，条件更新、延迟核账、报价封顶|以请求为单位选择唯一记账路径。生产权限防止绕过入口直接写表或调用底层 capture。所有变更者遵守同一锁序|
|实际使用价格被改写|已封版价目及费率不可改，请求引用固定版本|版本创建与封版按价目行串行，禁止回填已生效历史。发布时核验组合与档位，受理服务取可信时间、有效订阅及唯一规格。若现存等级和套餐不等价，先定映射|
|同一数量错配价档|清算校验件数、方向、时长、帧数、音频计量和规格外键|多档分配、图像质量到 variant 的映射、实际字符数、操作次数、供应商原生单位和汇率证据需在适配器核实。数据库不能从摘要重建媒体|
|原审计不识别结后退款|新增事件可回放全链路，原 GT 仍保留兼容实收|[旧审计](../../applications/hidata_backend/hidata_common_backend/src/service/generation_billing_audit.py#L155) 期望失败仅退整笔报价。先兼容退差加实收退款、通知补偿及文件撤权。未经适配不得开放结后退款|
|跨应用访问或过期密钥重放|外键、归属触发器、key_permits 和网段拒绝测试|所有读写路径复查旧策略与新策略。用户身份不可从请求正文信任。未配置数据库级行安全，不能授予租户直接 SQL 访问|
|重复执行和消息丢失|提交意图、租约和部分唯一索引，旧任务编号不变|新调度与旧恢复逻辑必须互斥。对无法证明未受理的任务禁止自动新提交，建立待核账队列和人工确认时限|
|同一事实多处存在|任务状态以 GT 为准，价格以原始快照和固定版本为准，钱包为唯一余额|核对旧计费快照、预留、流水、供应商运营余额和汇总差异。成本账单更正需要独立的审批和追加调整流程，本版只接受一份最终实扣|
|分区和审计增长|时间裁剪、窄索引、固定分区维护、归档演练|生产级冷热迁移、保留期、备份恢复演练与防篡改异地副本待定。管理角色仍能绕开普通写保护|
|旧表外键及发布回退|新对象集中在独立 schema，索引可独立回退|外键会影响被引用行的物理删除及 DDL 等锁。上线前验证账号注销、文件清理、历史任务清理和旧 ORM 删除收集器。先停用和软删，禁止直接级联删除整个 schema|

## 10. 分阶段实施计划

|阶段|实施内容|放行条件与退路|
|---|---|---|
|先行优化|按真实慢查询逐条评估 history、webhook 索引，无需安装新表|在脱敏副本核验结果、计划和写放大。未达目标按原运行 UUID 逐条回退，保留所有旧索引|
|P0|沿用原用户、账号、应用、Key、发布、文件与任务基础。新增 17 张目录、权限、渠道与审计表。建立别名、能力、端口和渠道映射，默认关闭新入口|逐模型比较原配置与候选路由。原版本缺失或连接未匹配时不得自动补猜。先影子读取，切回旧读取即可停用新功能|
|P1|新增 15 张计量、价目、请求、用量、日汇总与资金表。先在隔离库回放，再接只读计算对照，最后以新受理单为界切唯一记账路径|样本覆盖封顶、回执缺失、失败、重放和积分批次。原钱包与全量流水核对一致。未切写时无余额迁移，切后停止新路径受理并沿原路径清完既有预留|
|P2|新增 5 张文件、异步和通知表。先校验上传与输出归属，再启用租约、失败恢复、回调去重和逐次投递|逐应用放量，验证断网、过期、重复通知、恢复原渠道及旧 GT 读取。回退要保留回调事件和在途执行者，不得让旧 worker 重投已提交任务|

**总体回退顺序**　先禁新入口，保留原单后续查询和回调。按请求追完所有 held、unknown、通知租约和待处理文件。核对钱包、预留、采购、订单和用户可见结果。确认读端兼容后恢复原准入，撤回新增写权限。独立 schema 保留证据，索引按原批次回退。已发生真实交易时不能用旧库覆盖新账。详见 [验证范围、故障恢复与发布记录](VERIFICATION.md)。
