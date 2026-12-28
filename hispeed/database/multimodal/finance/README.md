# 请求资金与原积分钱包

[30_wallet.sql](30_wallet.sql) 是未来接入时的单一记账路径。安装脚本只在 `hs_mm` 创建对象。**本设计没有切换业务写入**。一旦接入调用，函数会在同一数据库事务内更新原钱包、原积分流水及 GT，不能与旧冻结、扣费、退款函数对同一单各执行一次。现有在途单继续使用原服务，不根据历史余额反推预留单。

## 一单的资金变化

令 Q 为锁定报价，C 为整单折算后积分，A = min(Q, C)。每次只允许一个动作，`(request_id,action)` 决定幂等。只有 `captured` 计入当前净扣。失联、上游已交付但本地结果待恢复时保持 `held`。

|动作|允许的起点与结果|可用变动|冻结变动|原流水类型|
|---|---|---:|---:|---|
|hold|pending GT → held|−Q|+Q|task_cost|
|capture|held 且 GT 在执行 → captured|Q−A|−Q|task_adjustment|
|release|held 且确认失败或允许取消 → released|+Q|−Q|task_refund|
|refund|captured 且 A>0，确认结后交付失败 → refunded|+A|0|task_refund|

无可用变化时不伪造原流水，包括按原价结算和免单。每步都追加资金事件及操作后的两项账户余额。冻结流水只按原约定更新元数据中的状态和清算明细。退差及退款另记新行。提交时延迟约束触发器核对动作集合、每个增减额、原流水归属、任务状态与净扣。事件不可更新、删除或截断。

例如 [发布记录](../../../RELEASE_NOTES.md) 中参考视频曾报价 373、实扣 338。用可用 1,000、冻结 0 的模拟钱包复算如下。

|时点|可用|冻结|本单累计净扣|
|---|---:|---:|---:|
|受理后|627|373|0|
|成功并退差 35|662|0|338|
|若结算后确认交付失败，另退 338|1,000|0|0|

第三行是假设的补偿场景。失败发生在清算前则直接释放 373。上游已产生成本依然保留在采购回执中。用户实收按整单各销售行合计后以每积分人民币价值上取整，再受报价封顶。例中若单价为 0.01 元，Key 预算从占用 3.73 元转为实耗 3.38 元。实际单价取每笔历史快照，不能按当前配置重新计算。

## 调用与事务边界

1. **受理**。沿用 [open_platform_service.py](../../../applications/hidata_backend/hidata_common_backend/src/service/open_platform_service.py#L386) 的应用内幂等摘要与请求哈希。先争用唯一键，重放只读原结果，异载荷返回冲突。新单在 `READ COMMITTED` 下先以 `FOR NO KEY UPDATE` 锁用户行，串行化同一用户的准入、Key 轮换和改限额。复核状态、权限、IP、应用归属、套餐、并发和日限额。按 [BillingMapper](../../../applications/hidata_backend/hidata_common_backend/src/mapper/billing_mapper.py#L196) 锁钱包并在锁内调用 `sync_account` 发放当前权益、处理到期批次。建立新 GT、挂上应用链接，保留 [open_key_budget.enforce](../../../applications/hidata_backend/hidata_common_backend/src/service/open_key_budget.py#L142) 的检查与封顶快照。写入不可变请求行，调用 `apply_wallet(id,'hold')`，保存报价快照、待投递消息、回调占位，然后才提交。新 GT 在本事务中创建，外部暂不可见。失败要回滚**整个**受理事务，不能仅回滚钱包函数后提交残缺 GT。提交后再投递。
2. **执行**。对已存在的任务先锁 GT，校验原始 `started_at` 执行权或任务租约，随后才锁预留、钱包、积分批次和原流水。不得先锁钱包再等已存在的 GT。调用上游、下载文件、上传对象与推送回调时不持有行锁。完整方案中 [31_settlement.sql](../31_settlement.sql) 让新增上游尝试和销售明细也先拿 GT 锁。若上游已受理、是否受理不明或已成功待交付，不凭超时自动解冻。默认的 24 小时 `hold_until` 仅作为巡检阈值，可按渠道 SLA 调整。
3. **成功**。同一事务保存供应商回执和最终计量、输出记录、原 `pricing_snapshot.settlement_result` 中的成本来源和证据。产品入口调用 `capture_request(id)`，要求执行成功且计价依据齐备。它计算积分后调用 `apply_wallet(id,'capture',C)`，后者写入实收、GT 终态、退差、双余额事件。下层入口也支持不含尝试的隔离钱包测试，禁止直接对外开放或让用户提交 C。结果文件绑定和通知待发记录同事务完成。该路径已写 GT 终态，不能重跑旧版的第二次终态更新。
4. **失败与取消**。确认不再有在途或已成功的尝试后调用 `apply_wallet(id,'release',NULL,'upstream_failed')`。原因码 `cancelled` 只允许尚未开始的任务。密钥轮换、过期、用户停用只阻止新受理，不阻断已受理任务的资金收尾。未关联 GT 的观测请求不能走钱包。
5. **结后全退**。经业务核查并在同一事务留存授权人、来源记录和退款依据，调用 `apply_wallet(id,'refund',NULL,'delivery_failed')`。保留原清算点数，GT 转为 failed，`cost_point` 归零，退回的是实收而非报价。相应输出文件须同步撤销使用权，重算原受理日汇总，退款日另按事件时间记账。此处不处理支付渠道原路退款和任意部分退款。
6. **重试**。同一动作相同参数返回当前预留状态。金额或原因码变化、解冻与扣费争用时的落败方、非法逆向状态都会报错。连接中断、提交结果不明时按原请求号与动作查询或重放。序列化失败或死锁重试整个事务，使用同一幂等键并限制次数。不要在一笔事务内关闭延迟约束。

### 预算与积分批次

- [现有 Key 规则](../../../applications/hidata_backend/hidata_common_backend/src/service/open_key_budget.py#L56) 以应用内所有共享同一预算的历史 Key 为一组，包括已停用的旧 Key。本次 GT 挂接后已包含在总额中。SQL 再按组求和，每笔活动任务取 `max(cost_point,quoted_point)`，终态取 `cost_point`，再各自乘原始 `numeric` 单价。超过硬限额或有金额但缺有效单价时整单拒绝。旧 Key 的空预算维持原无限额语义。不得把历史 GT 和新事件相加两次。
- [原积分批次规则](../../../applications/hidata_backend/hidata_common_backend/src/service/membership_points_service.py#L35) 先扣最早到期批次，再扣无标签余额。SQL 按时间戳和流水 ID 排序，冻结记录保留明细。退差从无标签余额开始，再逆序还原同批次，结后退款跳过已退回部分。例如两批 30 和 40 加无标签 30，冻结 90 后实扣 35，退差 55 分解为无标签 20 加第二批 35，再全退时只回第二批 5 和第一批 30。退款不延长有效期。退回已到期积分时同事务重新读取钱包并运行 `sync_account`，避免把旧内存对象写回。冻结若遇未清理的过期批次会拒绝。
- 预算复核扫描该 Key 家族的历史 GT，批次分配也可能遍历高频账户的历史流水。大账户需要分别压测锁等待和扫描成本。可在独立演练中对照 [现有可选汇总](../../optional/key_totals.sql)，核对回填、原子更新、冻结及轮换后再替换全量读取。现稿不依赖该可选对象。高频批次可另评估原流水有效批次的部分索引。本次没有向旧表增加索引或触发器。

## 核账与启用条件

以下查询是同一快照中的只读示例。第一条只覆盖新预留，第二条覆盖共用钱包的全部在途 GT。若另一业务也持有冻结，第二条需先纳入其持有量。结果非空应核实来源，禁止据此自动调账。

```sql
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT r.request_id,r.state,sum(e.delta_available) AS available_change,
       sum(e.delta_frozen) AS frozen_change
FROM hs_mm.reservations r
LEFT JOIN hs_mm.reservation_events e USING (request_id)
GROUP BY r.request_id
HAVING count(e.action)=0
    OR sum(e.delta_frozen) <> CASE WHEN r.state='held' THEN r.quoted_points ELSE 0 END
    OR sum(e.delta_available::numeric + e.delta_frozen)
        <> CASE WHEN r.state='captured' THEN -r.charged_points ELSE 0 END;

WITH active AS (
    SELECT user_id,sum(quoted_point) AS expected
    FROM hidata_common.generate_tasks
    WHERE status IN ('pending','processing') GROUP BY user_id
)
SELECT user_id,w.frozen_balance,a.expected
FROM hidata_common.user_point_accounts w FULL JOIN active a USING (user_id)
WHERE w.user_id IS NULL OR w.frozen_balance <> coalesce(a.expected,0);
COMMIT;
```

- 原 [generation_billing_audit.py](../../../applications/hidata_backend/hidata_common_backend/src/service/generation_billing_audit.py#L155) 对失败任务只认可整笔报价退回。存在已退差时，结后全退会形成“退差 + 退实收”两条流水。旧审计、报表、已投递成功回调的补偿协议和文件撤权需先支持此状态并通过回归，之后才可开放 `refund`。保留 [原充值核对](../../../applications/hidata_backend/hidata_common_backend/src/service/payment_credit.py#L43) 的订单、支付和发放唯一性。充值、套餐发放、手工调整与本函数共用钱包行锁，不能由请求预留流程重复发放。
- 所有函数按调用者权限执行，撤销 PUBLIC 执行权。应用仅通过内网受信任记账服务操作。专用服务角色才可使用所需函数及底层表的必要读写和行锁权限。网页、供应商、普通 Worker 和报表角色不得有直接写入权。当前脚本不创建角色、不授予运行权限，执行入口本身不能鉴别实际授权人，退款需业务授权、审计和服务隔离。数据库所有者仍有能力绕过触发器，审计副本应定期导出并校验。
- 回退时先停止新路径受理，按请求号让已有预留在原选定路径收尾，对账一致后再让新单用旧逻辑。保留审计证据，不删除历史事件，也不将已清算订单重投。

## 独立验证

在 `hispeed/` 运行下列命令。脚本使用项目虚拟环境的 psycopg 和指定版本的 PostgreSQL 命令行工具，自动新建仅 Unix 套接字可访问的临时集群，加载 00、10、20、30 和合成目录夹具，运行结束即关闭并回收。它不接收目标 DSN。

```sh
.venv/bin/python database/multimodal/finance/verify_wallet.py --bin /opt/homebrew/opt/postgresql@16/bin
.venv/bin/python database/multimodal/finance/verify_wallet.py --bin /opt/homebrew/opt/postgresql@17/bin
```

本地 PostgreSQL 16.15、17.11 均通过同单 8 路冻结、8 路结算、4 路结后全退，6 单争余额及 6 单争 Key 上限，清算与解冻竞争，换钥后极小精度超限，跨户、过期、无 GT、缺事件、重复和冲突拒绝，零价、封顶、混合积分批次，以及上游失联与终态判断。这里直接提供整数清算点数，测试范围限于钱包和额度，不代表生产吞吐量、Django 集成或真实上游验证。
