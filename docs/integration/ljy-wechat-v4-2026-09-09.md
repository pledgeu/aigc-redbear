# ljy 微信支付与 V4 表结构适配

来源：Gitee `origin/ljy` 的 `733d9cc5`（微信支付接入），相对此前 `94d30037` 的新增提交。当前工作区仍在 `cjk`，按支付文件增量集成并适配现有接口；没有用分支快照覆盖 Home、已有支付宝补账逻辑、V4 分域迁移或 `.env`。

## 支付行为

- 集成微信 Native 主动查单、查询结果结构、支付记录随订单返回、回调路由探测，以及渠道同步接口。保留当前更严格的支付宝原文验签与公共结算入口。
- `/hidata_backend_orders/payments/{payment_no}/reconcile` 同时支持支付宝和微信；分支新增的 `/wechat-pay/sync`、`/alipay/sync` 兼容入口调用同一流程，不另建入账路径。
- 微信下单和查单验证平台公钥签名，查单还校验 AppID、商户号、支付编号及应答时间；二维码必须来自通过验签的响应。
- 用户轮询、admin 主动同步和 `payment-recovery` 自动补偿调用同一事务：锁定订单、支付及账户，更新订单/支付并生成唯一的 `order_grant` 流水。已支付但缺失流水也可以恢复，不会因重复回调再次发放积分。
- 微信 `REFUND` 表示转入退款，不能视为待补发积分的成功支付。此状态显示核实提示，不自动增减积分。订单金额使用 `amount.total`，避免把使用代金券后的 `payer_total` 当成订单总价。[微信查单文档](https://pay.wechatpay.cn/doc/v3/merchant/4012526919)、[平台公钥验签](https://pay.wechatpay.cn/doc/v3/merchant/4013053249)。
- Home 积分中心保留原有样式；微信支付显示二维码及扫码说明，充值订单可选择具体支付尝试核实。admin 支持微信查单、渠道交易号检索、查单来源及关联积分流水。

## V4 关系与修复

生产库仍为 `hidata_v4_migration`。本次只读核对该库，并在单独的空数据库恢复同一套 schema 进行写入测试，没有复制生产用户数据，也没有修改生产表或余额。

| 数据 | V4 表与关联 |
| --- | --- |
| 订单 | `hidata_common.orders`，`user_id` 对应公共用户；套餐订单关联 `plan_id` |
| 支付尝试 | `hidata_common.payments.order_id` 对应订单数值主键，用户、金额、币种必须与订单一致 |
| 积分账户 | `hidata_common.user_point_accounts.user_id` 唯一；可用积分和冻结积分分开 |
| 充值流水 | `hidata_common.point_transactions`：`related_type=order`，`related_id=orders.id`，`transaction_type=order_grant` |
| 套餐订阅 | `hidata_common.user_subscriptions` 关联用户、套餐，重复支付通知不延长两次 |
| 消耗任务 | `hidata_ai.generate_tasks`，沿用 V4 模型对任务编号与数值主键的区分；累计消耗按成功任务最终 `cost_point` 汇总 |

隔离 PostgreSQL 实测发现：Django 对带 schema 的 `db_table` 生成 `FOR UPDATE OF "schema"."table"`，PostgreSQL 会报 `FOR UPDATE must specify unqualified relation names`。已修正订单、支付及订阅查询，使用不带 JOIN 的 `SELECT ... FOR UPDATE` 锁定目标行；订阅关联套餐需要时再读取，避免扩大锁范围。

现有防重索引已确认有效，包括渠道交易号唯一、每单仅一个成功支付、同单同渠道仅一个进行中支付、订单充值流水业务键唯一、每用户积分账户唯一。因此本次不新增支付业务表，也不重建原表。

API 启动检查新增支付相关六张表；Compose 的 `payment-recovery` 显式设置 `DATABASE_LAYOUT=domains`，防止补偿进程仍去访问旧 `public` 表。

可重复执行只读核验（在仓库根目录）：

```sh
DATABASE_LAYOUT=domains DATABASE_NAME=hidata_v4_migration .dev/venv/bin/python -m applications.hidata_backend.hidata_common_backend.scripts.check_payment_schema
```

检查字段、关键唯一索引、支付与订单的所有者/金额/币种关系，以及充值流水关联；不输出用户或交易明细，不进行修复写入。

## 验证与发布边界

- 119 项支付、积分与 admin 回归通过；3 项新旧布局启动检查通过。
- 从 V4 生产库只导出 DDL，在自动创建并最终删除的 PostgreSQL 隔离库验证真实 SQL、事务回滚、缺失账户创建、8 个并发回调只入账一次、主动查单恢复、退款状态拒绝发放、跨账号隔离、用户订单及 admin 流水关联、任务消耗统计、仅开启微信时的自动补偿，以及套餐续费和重复通知不重复延长订阅。
- 公共前端及 admin 执行 TypeScript 检查和 Vite 构建；模拟接口浏览器验证二维码、手机布局、到账余额刷新、具体支付尝试核实和 admin 微信同步。截图位于 `output/payment-qa/wechat-*.png`。
- `.env` 内容与本次开始时的 SHA-256 一致。现有本地支付宝、微信配置预检均为 ready；这只代表配置完整，不代替真实商户调用验收。
- 本次工作为本地代码集成与隔离验证，没有推送、发布线上镜像或发起真实收费。上线时需要一并更新公共后端、管理后端、两个前端和补偿进程，全部保持 V4 domains 布局。
