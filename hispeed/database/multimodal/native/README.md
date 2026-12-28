# 现网 GT 与多模态资金记录

原 GT 负责派发、轮询和交付。新请求在同一个 PostgreSQL 事务中写入 `hs_mm.requests`、`reservations`、`reservation_events`，复用原有 `point_transactions` 流水主键和整数积分钱包。一个 GT 一张预留单，每个资金动作最多一条事件。故障时整个事务回滚。新入口将调用者给出的 `max_points` 单独保存在内部快照。系统报价、客户上限和实际消费可独立核对。

## 适用范围

- 只登记已发布、带版本和价目的原生多模态订单。2026-12-16 安装时，31 个图像、6 个音频、45 个视频、66 个可接受媒体输入并返回文本的模型共 148 个，生成 276 个受理配置。理解类仅在文件归属与实际媒体类型匹配时登记。平台原有纯文本调用不纳入。
- `native_tx_v1` 的销售价目按已发布倍率封存。受理时核对 GT 归属、当前发布、Key、订阅、原报价积分单价、倍率、钱包冻结、流水和上限。普通任务的默认倍率 1.5，原生 Seedance 2.5 当前版本为 1.6。新版本单独建价目，旧版不改写。
- 归属依据为 `capabilities.profile`。只有专用执行器的任务在 GT 价格及链接快照使用 `hs_mm` 标记。原生单不设置该标记，也不创建第二份派发意图。幂等重放由原 API 读取原 GT。不可对 `native_tx_v1` 再调用 `apply_wallet`、`capture_request` 或 `worker.enqueue`。本批专用试用登录仍为 NOLOGIN。
- 原生成器失败或取消时先写 GT 状态再释放冻结。延迟到提交时检查最终状态和流水，可以同时核对退款。不要在处理中的事务执行 `SET CONSTRAINTS ALL IMMEDIATE`。有多个动作时以流水关联为准，冻结余量为观察时的钱包值。账户资金仍由原 ORM 唯一写入，计费和使用统计通过[受限视图](../production/README.md)统一核查。没有把历史单重新入账或伪造上游尝试。没有将估算金额记入最终采购回执。
- `hs_native_journal` 为无登录、无用户成员的函数所有者。普通运行账号不获新表写权限。三个触发器函数固定搜索路径，禁止 PUBLIC 调用，延迟检查也以该有限身份执行。数据库日志与审计可结合 `recorded_by` 确认发起会话。

## 运维

仅在已安装 P0 至 P2、运行角色和分档策略表的独立站使用。新建集群先做备份和禁网副本演练，生产文件使用维护身份和显式 `-v target_db=hispeed`。不要递归执行全部 SQL。生产顺序为 [rollout/install.sql](../rollout/install.sql)、[install.sql](install.sql)、[production/install.sql](../production/install.sql) 和 [verify.sql](verify.sql)。各脚本事务独立，核对目标库、角色和当前版本后运行。

- 发布新模型版本后在对外放行前执行 [refresh.sql](refresh.sql)，记录新的能力与封存价格。缺少映射的新版本继续由原流程负责，须排查新发布覆盖率。刷新没有自动定时任务。
- 紧急停止新登记可执行 [pause.sql](pause.sql)。此操作保留已有记录和在途终态处理器。确认原因消除并验证后，以维护账号在短事务恢复 `ALTER TABLE hidata_common.open_generations ENABLE TRIGGER native_journal_start`。不要停用 `native_journal_finish` 或删除资金事件。回退程序仍须让在途 GT 原地完结。
- `pg_dump` 不包含角色。在空的禁网集群按 [演练脚本](../../../deploy/releases/20261216-seedance-full/rehearse.sh) 先建基础组、服务身份和无登录 `hs_native_journal`，带 ACL 恢复。使用 `--no-owner` 时必须还原三项函数的受限所有权并核对 ACL，防止以超级用户执行。
- [trial.sql](trial.sql) 仅用于一次性禁网的生产副本，会在副本提交合成测试行，必须随容器一起销毁。用两笔独立事务分别模拟 API 和 worker 的写入顺序，覆盖全额、退差、失败、跨角色权限、冻结约束和重放归属。批量合成数据用于验证声明与事件约束，不用于证明每个模拟用户的余额或每个模型的实际可用性。并发及逐用户对账见 [load](../load/README.md)。
