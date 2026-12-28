# 5. 实体关系图

先看 [5.7](#57-业务请求与上游尝试) 区分请求、任务和上游尝试，再沿 [5.5](#55-销售价采购价与计费行) 和 [5.6](#56-充值订阅与钱包) 追踪一笔扣费。图中重复出现的同名实体指向同一张表。已有业务表位于 `hidata_common`，扩展表与视图位于 `hs_mm`。图中省略 schema、月分区子表和安装版本标记。

本章约定实线 `--` 表示数据库外键，虚线 `..` 表示业务键匹配、触发器校验或查询投影。同一对表间的多条复合外键合并展示。读图时看靠近实体的一端，双竖线表示恰好一个，圆圈和竖线表示零或一个，圆圈和三叉表示零到多个，竖线和三叉表示至少一个。例如 `requests ||--o{ attempts` 表示每次上游尝试归属一笔请求，一笔请求可以尚未提交，也可以有多次提交记录。

## 5.1 用户与权限

```mermaid
erDiagram
    direction LR
    users ||--o| user_profiles : "个人资料"
    users ||--o| phone_identities : "已验证手机号"
    users ||--o{ auth_sessions : "登录会话"
    roles |o..o{ users : "站点角色编码"
    users ||--o{ open_applications : "应用所有者"
    users ||--o{ application_members : "协作成员"
    open_applications ||--o{ application_members : "应用内授权"
    roles ||--o{ application_members : "仅应用角色"
    roles ||--o{ role_permissions : "授予"
    admin_permissions ||--o{ role_permissions : "权限点"
```

站点角色沿用 `users.role`，既有字符串没有指向新角色表的外键。成员表以应用和用户联合去重，复合外键将角色限制在应用范围内。应用所有者承担扣费，成为协作者不会改变付款账户。

## 5.2 API Key 与额度

```mermaid
erDiagram
    open_applications ||--o{ open_api_keys : "签发"
    open_applications ||--o{ open_api_key_budgets : "预算归属"
    open_api_key_budgets |o--o{ open_api_keys : "轮换沿用"
    open_api_keys ||--o| key_validity : "单个 Key 的有效期"
    open_api_key_budgets ||--o| key_policies : "家族策略"
    key_policies ||--o{ key_networks : "来源网段"
    key_policies ||--o{ key_models : "准入白名单"
    open_model_publications ||--o{ key_models : "正式发布标识"
```

旧凭据允许没有预算记录。接入策略时需校验预算和凭据同属一个应用。白名单绑定正式发布记录，别名不会额外授予访问权。统计通过请求中的具体 Key 归集，额度按预算家族共享。

## 5.3 模型与供应商

```mermaid
erDiagram
    ai_providers |o--o{ ai_models : "原模型来源"
    ai_models ||--o{ open_model_publications : "对外发布"
    ai_models ||--o{ open_model_publication_versions : "版本绑定"
    open_model_publications ||--o{ open_model_publication_versions : "发布历史"
    open_model_publications ||--o{ model_aliases : "别名"
    open_image_connections |o..o{ open_model_publications : "旧图片连接"
    open_media_connections |o..o{ open_model_publications : "旧媒体连接"
    open_model_publication_versions ||--o{ capabilities : "发布号与版本"
    capabilities ||--o{ ports : "输入输出槽位"
    modalities ||--o{ ports : "模态"
```

旧发布及其版本中的连接 UUID 由原服务解析。新能力记录固定到具体发布版本。每个输入输出组合拥有独立槽位，启用前必须具备输入、必需输出及至少一种必需媒体。图片和文字共同输入、音频和视频同时输出都可以在同一组合中表示。

## 5.4 渠道与路由

```mermaid
erDiagram
    ai_providers ||--o{ provider_accounts : "上游合同账号"
    ai_providers ||--o{ provider_models : "上游模型版本"
    provider_accounts ||--o{ channels : "端点与凭据修订"
    channels ||--o| channel_health : "最近健康状态"
    channels ||--o{ routes : "候选渠道"
    provider_models ||--o{ routes : "候选模型"
    capabilities ||--o{ routes : "可选路由"
    routes ||--o{ attempts : "提交时固定路由"
```

路由的两组复合外键保证渠道和上游模型来自同一供应商。按能力选择可用路由，再比较优先级和权重。对已受理或受理结果未知的上游任务，保留原尝试与查询渠道。健康表只存最新状态，历史故障见审计事件。

## 5.5 销售价、采购价与计费行

```mermaid
erDiagram
    capabilities ||--o{ tariffs : "能力定价"
    plans |o--o{ tariffs : "套餐专价"
    routes |o--o{ tariffs : "采购合同"
    tariffs ||--o{ rates : "逐维费率"
    meters ||--o{ rates : "计量口径"
    rates ||--o{ bill_lines : "版本与规格"
    requests ||--o{ bill_lines : "归属请求"
    attempts |o--o{ bill_lines : "仅采购行"
    tariffs ||--o{ requests : "锁定售价"
    tariffs ||--o{ attempts : "锁定采购价"
    bill_lines ||..|| line_amounts : "金额视图"
```

销售版本可以限定套餐，采购版本必须限定路由。每条计费行通过费率版本、计量码和规格匹配单价。普通销售逐行计算后汇总，按实际成本乘倍率的销售版本直接使用成功尝试的核验回执。`line_amounts` 是查询视图。

## 5.6 充值、订阅与钱包

```mermaid
erDiagram
    direction LR
    users ||--o{ user_subscriptions : "周期权益"
    plans ||--o{ user_subscriptions : "套餐"
    users ||--o{ orders : "下单"
    orders }o--o| plans : "可选订购套餐"
    users ||--o{ payments : "付款人"
    orders ||--o{ payments : "支付记录"
```

充值订单可以有多条支付记录。确认商户回执后，应按业务单号幂等发放积分。套餐订单还需核对订阅周期。

```mermaid
erDiagram
    users ||--o| user_point_accounts : "积分钱包"
    users ||--o{ point_transactions : "可用积分流水"
    user_point_accounts ||--o{ reservations : "按用户冻结"
    requests ||--o| reservations : "每单一份预留"
    generate_tasks ||--o| reservations : "绑定一个任务"
    reservations ||--|{ reservation_events : "资金动作"
    point_transactions |o--o| reservation_events : "可用额变动"
```

预留主键沿用请求号，任务主键另设唯一约束。提交时校验每张预留单必须具备冻结事件，后续只能解冻或清算，清算后允许一次全额退款。没有可用额变动时，资金事件保留冻结额变化，不生成零额旧流水。

## 5.7 业务请求与上游尝试

```mermaid
erDiagram
    open_applications ||--o{ open_generations : "应用幂等键"
    open_api_keys |o--o{ open_generations : "可选凭据"
    generate_tasks |o--o| open_generations : "占位后绑定任务"
    open_generations |o--o| requests : "沿用受理 UUID"
    open_applications ||--o{ requests : "应用边界"
    open_api_keys |o--o{ requests : "实际调用凭据"
```

`open_generations.task_id` 引用 `generate_tasks.id` 的整数主键。对外 GT 号存放在 `generate_tasks.task_id`。旧请求和未绑定 GT 的观测允许单独存在。

```mermaid
erDiagram
    users ||--o{ requests : "付款方"
    plans |o--o{ requests : "受理时套餐"
    capabilities ||--o{ requests : "发布能力"
    requests ||--o{ attempts : "提交序号"
    attempts ||--o| cost_receipts : "上游成本回执"
    requests |o--o{ http_logs : "提交重放或轮询"
```

同一请求可以有多次明确拒绝，但最多一条未被拒绝的尝试。未通过准入的 HTTP 调用也能写日志，不会因此创建收费请求。

## 5.8 模态用量与日汇总

```mermaid
erDiagram
    requests ||--o{ io_items : "每项输入或输出"
    ports ||--o{ io_items : "方向角色与模态"
    io_items ||--o| image_usage : "图像实测"
    io_items ||--o| audio_usage : "音频实测"
    io_items ||--o| video_usage : "视频实测"
    requests ||..|| request_report : "单请求报表视图"
    open_applications ||--o{ daily_usage : "按应用"
    open_api_keys |o--o{ daily_usage : "按凭据"
    capabilities ||--o{ daily_usage : "按模型能力"
    daily_usage |o..o{ requests : "按 UTC 受理日聚合"
```

件号在同单内唯一，专属明细的固定模态列参与复合外键，同一件不能同时写成图片和视频。辅助文本只在 `io_items` 标明方向与角色。`request_report` 每请求一行，`daily_usage` 按日重算已关联任务、预留的记录。未重算或不满足条件的请求可以尚无日汇总。

## 5.9 文件、结果与请求归属

```mermaid
erDiagram
    users |o--o{ files : "文件所有者"
    files ||--o| open_application_files : "直接上传映射"
    open_applications ||--o{ open_application_files : "上传应用"
    generate_tasks ||--o{ generate_task_outputs : "任务输出"
    users ||--o{ generate_task_outputs : "输出归属"
    files |o--o{ generate_task_outputs : "可选媒体文件"
```

直接上传和成功任务产出是两条不同的归属路径。绑定触发器会核对原文件、应用、用户及槽位。

```mermaid
erDiagram
    files ||--o| file_policies : "生命周期"
    open_applications ||--o{ file_policies : "访问边界"
    open_generations |o--o{ file_policies : "成功结果来源"
    file_policies ||--o{ request_files : "同一文件复用"
    requests ||--o{ request_files : "方向角色与序号"
    ports ||..o{ request_files : "绑定时校验槽位"
```

对象存储保存媒体内容，数据库保留对象键、版本、访问策略和关联。用量件号与文件序号口径不同，不能仅按序号关联两者。

## 5.10 异步任务与双向回调

```mermaid
erDiagram
    users ||--o{ generate_tasks : "任务所属用户"
    ai_models |o--o{ generate_tasks : "原执行模型"
    generate_tasks ||--o| task_control : "执行权"
    reservations ||--o| task_control : "同一任务的预留"
```

任务状态、进度和外部 ID 继续由原 GT 表管理。`task_control` 只管理下一步、重试和租约。

```mermaid
erDiagram
    channels ||--o{ callback_inbox : "上游验签渠道"
    attempts |o--o{ callback_inbox : "按上游作业号匹配"
    open_applications ||--o{ open_webhook_configs : "通知配置版本"
    open_webhook_configs ||--o{ open_webhook_deliveries : "受理时锁定配置"
    open_generations ||--o| open_webhook_deliveries : "应用通知事件"
    open_webhook_deliveries |o--o{ delivery_attempts : "应用通知外发"
    open_generations |o--o{ delivery_attempts : "逐任务通知外发"
```

入站事件可先于上游作业号落库，完成匹配后才能应用。每条外发尝试恰好绑定应用事件或逐任务通知之一，两种路径共用租约标记去重。

## 5.11 供应商对账

```mermaid
erDiagram
    generate_tasks |o..o| provider_balance_calls : "按公开 GT 号核对"
    provider_balance_accounts |o..o{ provider_balance_calls : "运营账号编码"
    provider_balance_accounts |o..o{ provider_balance_transactions : "余额变动"
    provider_balance_calls |o..o{ provider_balance_transactions : "任务扣费或更正"
```

旧运营余额表以编码和公开任务号核对，可能存在手工调账。一笔新采购成本按上游尝试取唯一回执，不能把旧余额流水再次加进成本。

## 5.12 系统配置与审计

```mermaid
erDiagram
    users |o--o{ operation_logs : "原管理端操作"
    users |o--o{ audit_events : "操作者可空"
    channels |o--o{ audit_events : "渠道故障或变更"
    login_guards {
        varchar key PK
        integer failures
    }
    system_configs {
        varchar config_key UK
        jsonb config_value
    }
```

登录防护与系统配置有各自的键。审计中的通用对象由 `object_type` 与 `object_id` 定位，模型上下架、调价和策略变更由事件类型区分。
