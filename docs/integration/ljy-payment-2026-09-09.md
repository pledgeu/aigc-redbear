# ljy 支付功能接入记录

来源：Gitee `origin/ljy`，提交 `94d300373def23a79347ceded2c46b808633e646`（支付宝支付接入）。

当前工作分支为 `cjk`。完整分支预合并出现 264 条冲突记录，涉及目录重构及大量非支付功能，因此本次仅迁移支付功能及必要适配，没有将整个 ljy 标记为已合并。改动保留在本地工作区，未推送远端。

## 功能和适配

- 支付宝网页支付、微信 Native 支付适配器、开发 mock、渠道配置检查。
- 套餐购买和积分充值，沿用来源分支的兑换比例：1 元 = 100 积分。
- 回调签名校验、金额和币种校验、重复通知幂等结算、审计字段脱敏。
- 收银台 `/payment`、返回页 `/payment/result`；从首页“用量统计”的“充值 / 购买套餐”进入。
- 保留当前 `/hidata_backend_orders` 和 `/hidata_backend_billing` 接口结构，适配前端请求、Vite 代理和 Nginx。
- 回调中的同步 Django 结算在线程池中执行，并在同一线程关闭数据库连接。
- 保留当前其他运行环境配置，仅为支付新增可选的 DEV_/TEST_/STAGING_/PROD_ 配置前缀。

## 运行配置

配置项见 `applications/hidata_backend/hidata_common_backend/.env.example` 的支付段，真实值由现有 `.env` 或部署平台提供。

支付宝启用需要 `ALIPAY_ENABLED=true`，配置 APP_ID、应用私钥、支付宝公钥、网关、通知和返回地址、`ALIPAY_METHOD=alipay.trade.page.pay`、`ALIPAY_PRODUCT_CODE=FAST_INSTANT_TRADE_PAY`。

通知地址应为 `https://<公网 API 域名>/hidata_backend_orders/payments/notify/alipay`，返回地址应为 `https://<前端域名>/payment/result`。微信通知路径为 `/hidata_backend_orders/payments/notify/wechat_pay`。

本机检查时只启用了 sandbox，支付宝和微信开关均为 false。没有修改真实凭据，没有发起真实交易或部署到服务器。代码测试不代表商户配置及公网回调已经完成验收。

## 验证

- 支付适配器、结算安全及 HTTP 接口测试：39 项通过。
- 公共前端：Node 24 下 vue-tsc 类型检查和 Vite 生产构建通过。
- 扩展回归：合计 48 项通过、1 项失败。失败项为 `test_home_navigation_regressions.py::test_owned_download_resolves_signed_legacy_library_url`，其测试文件和 `compatibility_upload_controller.py` 本次均未改动；断言期望首个查询过滤条件包含 user_id，但实际只包含 status。
- 原有 7 个未提交文件的补丁反向检查通过，确认原始改动保留。

原始未提交补丁和被覆盖文件备份：`/tmp/hidata-before-payment-20260909-102559`。
