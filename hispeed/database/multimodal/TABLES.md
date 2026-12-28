# 3. 数据表清单

按当前独立站库分工。共 70 张业务逻辑表，33 张沿用 Django，37 张放入独立的 `hs_mm`。点击表名可看逐列定义。关联列优先列出直接引用的表。已有发布记录中的连接 UUID、运营代码等软关联在第 5 章单列。

|表名|中文名称|模块|范围|核心职责|主要关联|
|---|---|---|---|---|---|
|[`users`](DICTIONARY.md#users)|用户及管理员|身份与权限|沿用|保存唯一登录名、密码摘要、角色和停用状态|← application_members、← audit_events、← auth_sessions、← files、← generate_task_outputs|
|[`user_profiles`](DICTIONARY.md#user_profiles)|用户资料|身份与权限|沿用|分离可编辑联系资料与登录身份|users|
|[`phone_identities`](DICTIONARY.md#phone_identities)|手机身份|身份与权限|沿用|记录已验证的手机号与凭据初始化|users|
|[`auth_sessions`](DICTIONARY.md#auth_sessions)|登录会话|身份与权限|沿用|设备级会话轮换、撤销与认证时间|users|
|[`login_guards`](DICTIONARY.md#login_guards)|登录保护|身份与权限|沿用|按不可逆主体键累计失败和冷却|认证主体摘要|
|[`roles`](DICTIONARY.md#roles)|角色目录|身份与权限|P0|区分站点角色和应用角色|← application_members、← role_permissions|
|[`admin_permissions`](DICTIONARY.md#admin_permissions)|权限点|身份与权限|沿用|统一管理功能授权编码|← role_permissions|
|[`role_permissions`](DICTIONARY.md#role_permissions)|角色授权|身份与权限|P0|将角色展开为权限点集合|admin_permissions、roles|
|[`open_applications`](DICTIONARY.md#open_applications)|客户应用|身份与权限|沿用|限定 Key、任务与文件的访问边界|users|
|[`application_members`](DICTIONARY.md#application_members)|应用成员|身份与权限|P0|为团队协作预留应用内角色，不转移钱包|open_applications、roles、users|
|[`open_api_key_budgets`](DICTIONARY.md#open_api_key_budgets)|密钥家族预算|凭据与额度|沿用|轮换后继续共享累计人民币上限|open_applications|
|[`open_api_keys`](DICTIONARY.md#open_api_keys)|应用密钥|凭据与额度|沿用|保存前缀和认证摘要，停用旧钥|open_api_key_budgets、open_applications|
|[`key_validity`](DICTIONARY.md#key_validity)|密钥有效期|凭据与额度|P0|按具体 Key 绝对过期|open_api_keys|
|[`key_policies`](DICTIONARY.md#key_policies)|家族访问策略|凭据与额度|P0|限制读写、网络、模型与并发和日额度|open_api_key_budgets|
|[`key_networks`](DICTIONARY.md#key_networks)|允许网段|凭据与额度|P0|匹配 IPv4 和 IPv6 客户端地址|key_policies|
|[`key_models`](DICTIONARY.md#key_models)|允许模型|凭据与额度|P0|以发布主键限制调用范围|key_policies、open_model_publications|
|[`ai_providers`](DICTIONARY.md#ai_providers)|供应商|模型与路由|沿用|保留现有供应商主体与启停状态|← ai_models、← provider_accounts、← provider_models|
|[`ai_models`](DICTIONARY.md#ai_models)|内部模型|模型与路由|沿用|复用旧适配器的默认模型和参数|ai_providers|
|[`open_image_connections`](DICTIONARY.md#open_image_connections)|图像连接|模型与路由|沿用|兼容原版图像连接与加密凭据|发布及历史版本 UUID|
|[`open_media_connections`](DICTIONARY.md#open_media_connections)|媒体连接|模型与路由|沿用|保留历史媒体执行配置|发布及历史版本 UUID|
|[`open_model_publications`](DICTIONARY.md#open_model_publications)|模型发布|模型与路由|沿用|维护稳定标识、当前版本和上下架|ai_models|
|[`open_model_publication_versions`](DICTIONARY.md#open_model_publication_versions)|发布版本|模型与路由|沿用|保留历史执行快照和旧连接引用|ai_models、open_model_publications|
|[`model_aliases`](DICTIONARY.md#model_aliases)|模型别名|模型与路由|P0|把外部名称解析到唯一发布|open_model_publications|
|[`modalities`](DICTIONARY.md#modalities)|模态字典|模型与路由|P0|登记媒体和辅助文本编码|← ports|
|[`capabilities`](DICTIONARY.md#capabilities)|能力组合|模型与路由|P0|按发布版本区分业务、处理方式与参数|open_model_publication_versions|
|[`ports`](DICTIONARY.md#ports)|输入输出槽位|模型与路由|P0|声明模态方向、角色、数量及限值|capabilities、modalities|
|[`provider_accounts`](DICTIONARY.md#provider_accounts)|供应商账号|模型与路由|P0|区分合同账号、新单开关|ai_providers|
|[`provider_models`](DICTIONARY.md#provider_models)|供应商模型|模型与路由|P0|上游产品及其版本清单|ai_providers|
|[`channels`](DICTIONARY.md#channels)|渠道修订|模型与路由|P0|固定端点、协议和密钥版本|provider_accounts|
|[`routes`](DICTIONARY.md#routes)|能力与渠道映射|模型与路由|P0|绑定上游产品、能力、流量权重和优先级|capabilities、channels、provider_models|
|[`channel_health`](DICTIONARY.md#channel_health)|渠道健康|模型与路由|P0|保存最新观测与熔断状态|channels|
|[`plans`](DICTIONARY.md#plans)|套餐及价格等级|套餐与交易|沿用|维护订阅价格、周期积分和使用权益|← orders、← requests、← tariffs、← user_subscriptions|
|[`user_subscriptions`](DICTIONARY.md#user_subscriptions)|用户订阅|套餐与交易|沿用|记录套餐有效期与权益快照|plans、users|
|[`orders`](DICTIONARY.md#orders)|充值与套餐订单|套餐与交易|沿用|用户侧幂等交易和产品快照|plans、users|
|[`payments`](DICTIONARY.md#payments)|支付记录|套餐与交易|沿用|区分支付尝试、到账和退款|orders、users|
|[`user_point_accounts`](DICTIONARY.md#user_point_accounts)|积分钱包|套餐与交易|沿用|唯一可用和冻结余额|users|
|[`point_transactions`](DICTIONARY.md#point_transactions)|积分流水|套餐与交易|沿用|充值、冻结、退差、退款和批次分配|users|
|[`provider_balance_accounts`](DICTIONARY.md#provider_balance_accounts)|上游运营余额|套餐与交易|沿用|记录按运营代码统计的供应商余额|运营代码|
|[`provider_balance_calls`](DICTIONARY.md#provider_balance_calls)|上游成本兼容记录|套餐与交易|沿用|保留原任务级成本及来源|GT 号、运营代码|
|[`provider_balance_transactions`](DICTIONARY.md#provider_balance_transactions)|上游余额流水|套餐与交易|沿用|记录供应商账户变动|运营代码、GT 号|
|[`meters`](DICTIONARY.md#meters)|计量字典|计价与资金|P1|明确原单位与允许的测量来源|← rates|
|[`tariffs`](DICTIONARY.md#tariffs)|价目版本|计价与资金|P1|按套餐或渠道锁定生效价格|capabilities、plans、routes|
|[`rates`](DICTIONARY.md#rates)|费率明细|计价与资金|P1|组合计费维度、规格和计价块|meters、tariffs|
|[`cost_receipts`](DICTIONARY.md#cost_receipts)|采购实扣凭证|计价与资金|P1|独立记录每次尝试的实付金额与汇率|attempts|
|[`bill_lines`](DICTIONARY.md#bill_lines)|计费行|计价与资金|P1|按版本和规格累计原始数量|attempts、rates、requests|
|[`reservations`](DICTIONARY.md#reservations)|请求预留|计价与资金|P1|绑定任务及报价，驱动资金状态|generate_tasks、requests、user_point_accounts|
|[`reservation_events`](DICTIONARY.md#reservation_events)|资金事件|计价与资金|P1|逐动作核对可用与冻结两个变动|point_transactions、reservations|
|[`open_generations`](DICTIONARY.md#open_generations)|应用受理链接|请求与用量|沿用|按应用占用幂等键、保存请求与发布快照|generate_tasks、open_api_keys、open_applications|
|[`requests`](DICTIONARY.md#requests)|业务请求|请求与用量|P1|绑定身份、发布能力及售价，为事实表提供全局主键|capabilities、open_api_keys、open_applications、open_generations、plans、tariffs、users|
|[`attempts`](DICTIONARY.md#attempts)|供应商提交尝试|请求与用量|P1|保留上游受理状态、成本版本与渠道|requests、routes、tariffs|
|[`http_logs`](DICTIONARY.md#http_logs)|网关访问日志|请求与用量|P1|区分传输请求、重放、拒绝和耗时|requests|
|[`io_items`](DICTIONARY.md#io_items)|实际输入输出|请求与用量|P1|按方向记录每个逻辑媒体件或辅助文本|ports、requests|
|[`image_usage`](DICTIONARY.md#image_usage)|图片用量|请求与用量|P1|每张图片实际尺寸与质量档|io_items、io_items_202611、io_items_202612、io_items_202701、io_items_202702|
|[`audio_usage`](DICTIONARY.md#audio_usage)|音频用量|请求与用量|P1|按方向记录时长及供应商提供的音频计量|io_items、io_items_202611、io_items_202612、io_items_202701、io_items_202702|
|[`video_usage`](DICTIONARY.md#video_usage)|视频用量|请求与用量|P1|逐视频记录生成、封装时长及画幅和帧数|io_items、io_items_202611、io_items_202612、io_items_202701、io_items_202702|
|[`daily_usage`](DICTIONARY.md#daily_usage)|用量日汇总|请求与用量|P1|按应用、凭据和能力重算成功率与净积分|capabilities、open_api_keys、open_applications|
|[`generate_tasks`](DICTIONARY.md#generate_tasks)|生成任务|任务与文件|沿用|复用 GT 号、提交状态、进度、计价快照与结果|ai_models、users|
|[`generate_task_outputs`](DICTIONARY.md#generate_task_outputs)|任务输出|任务与文件|沿用|排列文件及识别结果|files、generate_tasks、users|
|[`files`](DICTIONARY.md#files)|对象元数据|任务与文件|沿用|定位私有媒体并保存格式、大小及校验值|users|
|[`open_application_files`](DICTIONARY.md#open_application_files)|应用上传归属|任务与文件|沿用|校验直接上传文件的所属应用|files、open_applications|
|[`file_policies`](DICTIONARY.md#file_policies)|文件访问与生命周期|任务与文件|P2|约束应用、来源、有效期和删除确认|files、open_applications、open_generations|
|[`request_files`](DICTIONARY.md#request_files)|请求文件关联|任务与文件|P2|按槽位挂接文件及序号|file_policies、requests|
|[`task_control`](DICTIONARY.md#task_control)|异步执行权|任务与文件|P2|按租约、下一步及超时阈值协调恢复|generate_tasks、reservations|
|[`system_configs`](DICTIONARY.md#system_configs)|系统配置|系统与通知|沿用|保留现行定价、限流、权限等配置键|按配置键读取|
|[`operation_logs`](DICTIONARY.md#operation_logs)|管理员操作日志|系统与通知|沿用|记录后台操作主体、结果与资源|users|
|[`audit_events`](DICTIONARY.md#audit_events)|系统审计与渠道事件|系统与通知|P0|追加记录变更、故障及其主体|channels、users|
|[`open_webhook_configs`](DICTIONARY.md#open_webhook_configs)|应用回调版本|系统与通知|沿用|固定通知目的地和加密签名密钥|open_applications|
|[`open_webhook_deliveries`](DICTIONARY.md#open_webhook_deliveries)|应用回调事件|系统与通知|沿用|每一受理链接管理一条投递状态|open_generations、open_webhook_configs|
|[`delivery_attempts`](DICTIONARY.md#delivery_attempts)|逐次对外投递|系统与通知|P2|按租约记录应用级及逐任务回调尝试|open_generations、open_webhook_deliveries|
|[`callback_inbox`](DICTIONARY.md#callback_inbox)|上游通知收件箱|系统与通知|P2|按渠道、供应商任务和事件去重|attempts、channels|

此外保留安装标记 `public.hispeed_schema_version`。它只有 `version integer NOT NULL PRIMARY KEY`，无默认、外键或额外索引，唯一值 1 标识独立站 v1。该标记不属于业务表。两个查询视图 `hs_mm.line_amounts`、`hs_mm.request_report` 分别给出逐行金额和请求级实收/实付情况。月分区以父表名加 `_YYYYMM` 命名，不单独计数。

[详细字段](DICTIONARY.md) · [总方案](README.md)
