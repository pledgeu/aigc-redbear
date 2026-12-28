# SDK

客户端以 API Key、Base URL、公开模型名调用同一套图片、音频、视频异步接口。
本目录的两个包尚未发布到 npm 或 PyPI，请从本地源码安装。

| SDK | 环境 | 安装与示例 |
| --- | --- | --- |
| `hidata-sdk`，导入 `hidata` | Python 3.10+ | [Python 使用说明](python/README.md) |
| `@hidata/sdk` | Node.js 20+，ESM | [Node.js 使用说明](javascript/README.md) |

Base URL 支持站点源地址或完整 `/api/open/v1` 地址。调用前从 `models()` 读取当前发布的模型 ID、参数和素材角色。API Key 保存在客户服务端；浏览器控制台沿用 Cookie 与 CSRF。

两端均支持私有文件上传、报价、幂等受理、查询、等待、全部结果下载，以及 Standard Webhooks v1 原始字节验签。SDK 保留未来新增的响应字段，拒绝向其他源站和重定向地址发送认证。提交前在业务数据库保存幂等键和请求，超时后使用同键同参恢复任务。

Webhook 为每个受理时启用回调的任务保留配置版本，终态事件 ID 跨重试不变。每次投递时间戳重新签名。密钥轮换后，接收端可向验签函数传入 `[旧密钥, 新密钥]`，直至旧任务和旧投递排空。验签通过后，应用仍需用事件 ID 持久化去重并快速返回 2xx。
