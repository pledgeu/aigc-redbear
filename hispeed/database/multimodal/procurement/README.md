# 多模态渠道与供应商实扣核验

本目录针对 2026 年 12 月 16 日的三笔独立站验收订单。供应商按请求提供人民币金额，销售侧复用当时的价格版本、倍率和积分面值。图像和语音只在隔离副本中启用回执计费。视频仍由原生适配器管理。

## 生产只读复核

在 `hispeed/` 运行，使用受控连接和已禁用验收账号的任一原始任务号。接入权限组后可以用 `hs_mm_observer` 的成员执行。保留同目录的 `_evidence.sql`。

```sh
psql -X -v ON_ERROR_STOP=1 -v pilot_gt="${PILOT_GT:?}" -f database/multimodal/procurement/reconcile.sql
```

只读事务在同一快照中按应用和 Key 找到三笔订单。检查旧版本、任务及回执的真实供应商、供应商任务号、连接、路由修订、账本来源、金额、报价和客户实际扣分。对照失败会返回非零退出码。结果不包含提示词、密钥、客户账号、上游任务号或地址。

| 样本 | 实际供应商路径 | 台账状态 | 采购计量 | 用户报价 → 实扣 |
|---|---|---|---:|---:|
| Seedream 5.5 v6 | 绑定的 open_media_v1 连接 | settled | 117432 微元 | 44 → 18 |
| 豆包 TTS 2.0 v6 | 绑定的 open_media_v1 连接 | settled | 10174 微元 | 2 → 2 |
| Seedance 2.5 v1 | 目录 dreamkey，实际 osprey | estimated | 1.7654 元估算上限 | 308 → 283 |

该核验比较多个已落库的内部记录，供应商台账也源于任务数据。正式财务对账还需要供应商独立账单。视频即使销售快照中出现 `supplier_receipt`，采购核算仍遵循 `provider_balance_calls.cost_source`，估算金额不得作为已结算成本或固定单价。未来取得折扣账单、模型换版、客户价格调整或新增通道后，应重新核对证据。

## 禁网副本演练

仅在一次性、禁网、未连接业务 worker 的 PostgreSQL 恢复副本运行。要求库名 `hsmm_pilot`、Unix socket、`listen_addresses=''`，且仍为首批上线的 3 个能力、2 条路由、3 个销售价目，没有新路径订单、采购价或健康记录。使用副本管理员运行一次。

```sh
psql -X -v ON_ERROR_STOP=1 -d hsmm_pilot -v pilot_gt="${PILOT_GT:?}" -f database/multimodal/procurement/enable_pilot.sql
```

该事务复核前述三单，为图像、语音的原路由分别封存按实扣金额计价的采购版本，明确计量 `supplier.units` 每单位为 0.000001 CNY，并写入**模拟**健康和演练审计。每笔新请求都应先取得对应参数和版本的供应商报价，再以同一任务、同一账号的最终实扣金额结算。示例金额只用于离线回放。

```python
from decimal import Decimal
from database.multimodal.gateway import billing
from database.multimodal.procurement.settlement import receipt_args

proof = receipt_args(reference="replay-1", amount_cny=Decimal("0.117432"), source="settled")
# 由 worker 在同一成功任务的交付事务中调用
charged = billing.settle(request_id, items, **proof)
```

`receipt_args` 从同一笔已核验金额构造回执和计量行，拒绝浮点数、估算值、非正金额、超出微元精度或 bigint 上限的金额。计量单位只表示本合同的货币换算。每笔请求按实际金额单独计量，供应商调整单价时无需把历史价格写成新的固定单价。调用方负责验证上游签名、原币种 CNY、供应商账号、提交任务号、价格版本及回执唯一性。遇到精度不支持或证据不完整，保留预留并转核查，禁止自行舍入或重复派发。

有已扣费订单后可用副本管理员或受信任的 `hs_mm_pilot` 运行以下只读核查。覆盖所有新路径已扣及后续退款的订单，同时核对采购回执、计量行、计价版本、整单上取整与封顶扣费。退款后保留供应商成本。该脚本不检查未捕获资金的订单。演练结束销毁副本，禁止将模拟健康记录提升到生产。

```sh
psql -X -v ON_ERROR_STOP=1 -d hsmm_pilot -f database/multimodal/procurement/verify_captures.sql
```

## 自动回归

```sh
.venv/bin/python -m database.multimodal.procurement.verify --bindir "$(pg_config --bindir)" --with-roles
```

该命令只使用新建的临时 socket 集群与合成夹具，在本地验证受限角色、三类订单、错配及缺失拒绝、精度、重复启用拦截、熔断、真实 PG 资金预留、结算和全额退款。不读取既有数据库或供应商凭证，不调用外部模型。
