# 生产多模态任务只读核查

[install.sql](install.sql) 在已有 `hs_mm_observe` 中新增 5 个带 security_barrier 的只读视图。所有视图使用已提交记录，不新增请求、余额、计费事件、供应商调用或队列消息。授权范围为已有 `hs_mm_observer` 组，运行服务未增加授权。此投影可以覆盖历史订单，实际扣款和执行归属以原业务交易及对应的写入适配器为准。安装视图本身不会改变执行流程。

|视图|粒度|用途与限制|
|---|---|---|
|media_requests|一条已有 GT 的多模态 API 或试用请求|跟踪 GT、版本、状态、派发、应用回调和复核。原系统以 `original` 标识，新发布能力采用 `hs_mm`，经原生执行器且使用新预留记录的专属能力采用 `native_tx_v1`，关联冲突标记为 `review`|
|media_funds|每请求一行|按同一用户和 GT 关联预扣、退差、退款三种原流水，再与新预留核对。净扣含在途冻结，统计消费用终态 `charged_points`。免费单不强求积分交易，`consistent=false` 需按 GT 复核|
|media_channels|每请求一行|分别显示声明供应商、执行通道、最近的非拒绝尝试、独立回执和采购台账。若原生任务没有新尝试，保留原供应商记录，绝不虚构渠道 ID。Seedance 主备标识冲突时实际通道置空。台账同步前的状态、估算、人工覆盖、缺少凭据均独立呈现|
|media_items|每个实际媒体输入或输出一行|同方向、同模态优先用 P1 分区用量，否则投影原输入快照和产物元数据。 `item_no` 为对应来源的件号、输入顺序或原产物行号。历史 `native_metadata` 仅代表原系统留存字段，时长可能是供应商值或估计值，未知留空。厘清实际编解码参数时应核验文件|
|seedance_specs|每个原生 Seedance 2.5 任务、每项规格一行|比较落库任务参数和最终摘要中留存的供应商元数据。自动值、未填写、未返回、冲突及保密项单列。未返回不代表一致。核实实际 HTTP 出站内容需要和 AIEND 传输证据、成片测量值配套|

仅统计有任务号的已受理请求，支持文本提示生成媒体和带真实媒体的识别、理解类输入。纯文本请求、报价和鉴权拦截不在此处。视图不返回提示词、文件地址、Key、凭据、未筛选 JSON、回调地址、草稿任务号或安全标识。只读账号仍属内部人员，不对客户提供跨账号数据查询。

## 部署与核验

保留 `../roles/` 及 `../canary/access/` 的脚本相对路径。依赖独立站 PostgreSQL 16 及以上、完整 Django v1、P0 至 P2、已标记的角色和分离服务账号。在目标主机维护会话核对目标库、备份及服务基线后，单次运行安装，再执行只读检查。安装遇到重名对象整笔回滚。已有安装只运行 verify.sql。脚本不会向客户端授予操作员权限。

```sh
psql -X -d hispeed -v ON_ERROR_STOP=1 -v target_db=hispeed -f database/multimodal/production/install.sql
psql -X -d hispeed -v ON_ERROR_STOP=1 -v target_db=hispeed -f database/multimodal/production/verify.sql
```

[verify.sql](verify.sql) 在一致性快照内验证身份、视图数量与唯一性、角色权限，并按状态汇总。`funds_review`、`cost_review`、`unconfirmed` 是供复核的计数，出现非零时需要调查任务来源、未终态或同步滞后等原因。全量核验受 15 秒超时限制，数据增大后在只读副本按时间窗核查。

运维人员使用只读身份按己方持有的 GT 查询。使用 psql 的 `-v gt=...` 传入业务任务号，不传令牌。

```sql
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT m.writer,m.status,m.needs_review,f.quoted_points,f.charged_points,f.held_now,
       f.adjustment_points,f.refund_points,f.consistent,c.actual_provider,c.cost_state,c.ledger_cny
  FROM hs_mm_observe.media_requests m
  JOIN hs_mm_observe.media_funds f USING (request_id,gt)
  JOIN hs_mm_observe.media_channels c USING (request_id,gt)
 WHERE gt=:'gt';
SELECT * FROM hs_mm_observe.media_items WHERE gt=:'gt' ORDER BY direction,item_no;
SELECT param,requested,returned,comparison
  FROM hs_mm_observe.seedance_specs WHERE gt=:'gt' ORDER BY param;
COMMIT;
```

停止使用后，按与安装一致的目标和身份运行 [rollback.sql](rollback.sql)。该脚本校验专属标记并以 RESTRICT 删除本次 5 个视图，拒绝级联或删除业务数据。需要回退基础角色时，应先回退这些依赖视图。

## 隔离复验

仅在本机新建临时集群，禁用 TCP 监听，使用合成数据和 Unix socket。脚本不使用已有站点数据库或上游。 `fixture.sql`、`normalized.sql` 和 `assertions.sql` 仅供 [verify.py](verify.py) 的隔离测试，不进入部署步骤。

```sh
for v in 16 17
do
  .venv/bin/python -B -m database.multimodal.production.verify --bindir "/opt/homebrew/opt/postgresql@${v}/bin" || exit 1
done
```

PostgreSQL 16.15 和 17.11 均通过 45 张 Django 原表和 P0 至 P2 的复验，包括纯文本排除、音频识别、Seedance 估算与参数冲突、跨来源用量去重、主备标识矛盾、预留和退款、普通登录权限、敏感样本拒绝、回退及重装。该结果仅表示隔离验证，生产实际状态以对应上线记录为准。
