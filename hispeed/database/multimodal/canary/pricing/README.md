# 内部图音试用价目和数据库准入

仅适用于本批广州独立站的 v1 数据库、P0 至 P2、首批目录对照和[分离的运行角色](../access/install.sql)。以下命令从独立站的 `hispeed/` 执行。启用前必须保证旧派发、领取、恢复、取消及钱包均已按 GT 归属隔离。内部入口和执行器还必须验证独立账号、Key、应用、参数摘要、幂等键、原平台访问范围和单笔可信报价。安装数据库对象本身不会调用供应商。

|槽位|模型及版本|配置|单笔上限|上游提交许可|
|---|---|---|---:|---|
|fault|豆包 TTS 2.0 v6|internal_fault_v1|2 分|无，申请预留后在同一笔补偿事务中释放并结束调度|
|image|Seedream 5.5 v6|internal_live_v1|44 分|最多 1 次|
|audio|豆包 TTS 2.0 v6|internal_live_v1|2 分|最多 1 次|

## 启用与限制

1. [启用脚本](enable.sql)接受正式站 `hispeed` 或已隔离的 `hsmm_canary` 副本。指定独立正常用户（账号以 `hsverify_mm_` 开头）、唯一应用及 Key，初始余额 46 分、冻结 0、无历史任务、无启用的应用通知。Key 预算 0.46 元。数据库按单笔、按 Key 家族和账户余额分别控制上限。
2. 仅为本轮创建新的能力、通道及价格版本。复用既有供应商账号和模型，凭据保存为已有连接的引用。初始健康时间来自过去 24 小时内同一连接、版本、供应商和上游任务号的成功订单及已结算采购记录。额外发布不更改旧 `verify_single_v1` 费率或路由，未启用任何视频采购。
3. 报价取实时供应商成本上界。按本次发布使用 1.5 销售倍率和每积分 0.01 元，按整单向上取整、受报价封顶。采购按原渠道核实的最终人民币回执进入 [receipt_args](../../procurement/settlement.py)，费率记录每个供应商单位为 0.000001 元。不要用上次单笔金额或估算值代替真实回执。
4. [准入触发器](_gates.sql)及两个部分唯一索引只对本次三个能力编号生效。每个能力只允许一笔请求，每个实单至多记录一个提交意图。即使更换幂等键或上游拒绝，也不能重新派发。故障能力需要用同一价目机制报价预留，数据库触发器会拒绝为其创建上游尝试。提交意图落库后，执行器必须只在取得首次权利时提交一次，任何状态不明的网络故障都必须查原单。数据库约束不能阻止不遵守此约定的外部网络客户端。
5. 两小时限期从启用事务开始。请求及首个提交均复核 `hs_login_pilot`、有效期、已核准身份、发布及价目、唯一健康路由、连接和模型。撤销或过期不影响既有尝试继续查单、交付和清算。普通客户的目录、原路由和余额不由本批脚本修改。该方案为一次性小批量试用，后续新批次不可重用本次槽位和幂等键。

在受控会话中传入维护连接、预先确定的目标库以及本次测试用户和应用、Key 的数据库编号。禁止将 Bearer 密钥或密码传入参数。使用整套文件并保留相对目录。**启用和回退均需单独选择，不能批量执行所有 SQL。**

```bash
set -eu
pricing=database/multimodal/canary/pricing
args=(-X -v ON_ERROR_STOP=1 -v target_db="${TARGET_DB:?}" -v qa_user="${QA_USER:?}"
      -v qa_app="${QA_APP:?}" -v qa_key="${QA_KEY:?}")
psql "${args[@]}" -f "$pricing/enable.sql"
psql "${args[@]}" -f "$pricing/verify.sql"
```

先完成故障演练。其 GT 应失败并标记 `INTERNAL_FAULT`，2 分全额释放、余额回到 46、无提交尝试，再分别提交图音两笔。新系统按冻结总额展示时，三单预留累计可为 48 分，其中演练的 2 分已先退回。真实两单上限合计 46 分。

## 验收、停用及回退

- [verify.sql](verify.sql) 在只读快照内核对本批身份、对象、价目、路由和约束，输出槽位、时限、是否受理和提交、GT 与调度及钱包状态。enabled 反映管理开关，仍需同时核对 expires_at 和已用槽位。执行时使用能读原表及扩展表的维护连接。
- [verify_results.sql](verify_results.sql) 要求两笔成功交付和一笔受控故障，核对 6 个预留事件、原流水、实际净扣、独立回执和采购行、图音用量、归属及输出文件。全部终态且旧台账完成同步后再要求 `require_sync=on`。停用路由、撤销 Key 及禁用账号后仍可复核。故障未产生供应商作业，旧台账可无记录或保持不可计费。旧采购台账与回执可能来自同一数据源，仍须另行核对供应商正式账单。
- [disable.sql](disable.sql) 只停止本批新受理与新提交。保留槽位、审计、有效的旧提交记录及未决款项。停止接流后必须按原 GT 归属核对在途、未知及待交付结果。停用不会主动取消已获得提交权的外部网络操作。对未提交的待办单，确认无上游尝试后再按可信入口释放。不要以超时直接解冻。
- [rollback.sql](rollback.sql) 仅限尚未生成任何本批请求时使用。事务内停用并撤销槽位读取权限，保留已封版费率和停用记录，不清理业务账证。已有实单时该脚本拒绝执行，改用停用方式。移除或更换数据库角色前须核对残留对象依赖。

```bash
psql "${args[@]}" -f "$pricing/verify_results.sql"
psql "${args[@]}" -v require_sync=on -f "$pricing/verify_results.sql"
psql "${args[@]}" -f "$pricing/disable.sql"
psql "${args[@]}" -f "$pricing/verify.sql"
```

## 本地验证

[verify.py](verify.py) 仅创建临时 PostgreSQL 集群，使用禁用 TCP 的独立 Unix socket，演练结束后清理。只用合成身份、文件元数据和供应商回执。验证错库和错身份拒绝、重复启用拒绝、空批回退、故障无法派发及释放、图音两单冻结和领取、变更连接拦截、重复请求拒绝、有单回退拒绝、停止接流后结算、停用身份后的完整账务核验、未同步及金额差异告警。

```sh
.venv/bin/python -B -m database.multimodal.canary.pricing.verify --bindir /opt/homebrew/opt/postgresql@16/bin
.venv/bin/python -B -m database.multimodal.canary.pricing.verify --bindir /opt/homebrew/opt/postgresql@17/bin
```
