# WaveSpeed 协议接入与延迟设计研究

核查日期为 2026-12-08，时区 Asia/Shanghai。本轮读取官方文档和固定提交的公开 SDK、ComfyUI 与 n8n 源码。API 产品页和客户端代码可以确认调用合同，商业后台的调度、数据库和实际 GPU 容量仍需独立证据。本文没有进行同模型付费延迟对比，未给出 HiSpeed 与 WaveSpeed 的性能排名。

## 用户填写 Key、URL、模型名时实际依赖什么

WaveSpeed 的媒体调用使用模型专属路径，LLM 使用独立的兼容协议入口。同一 Key 可以复用，客户端仍须选择支持的协议、请求字段和返回格式。当前媒体文档示例使用原生预测 API，本轮没有确认一套将所有媒体模型映射为 OpenAI Images、Videos、Audio 的统一官方入口。[媒体提交](https://wavespeed.ai/docs/submit-task) · [LLM 概览](https://wavespeed.ai/docs/llm-service-overview)

| 调用类型 | 对外合同 | 接入时需要确认 |
| --- | --- | --- |
| 媒体异步 | `POST https://api.wavespeed.ai/api/v3/{完整模型ID}`，后查 `GET /api/v3/predictions/{id}/result` | 模型 ID 可带多个 `/`，输入因模型而异，成功提交必须有可恢复 ID |
| 媒体同步尝试 | 同一路径和输入，增加 `enable_sync_mode=true` | 等待窗口结束后任务继续执行，客户端必须识别处理中响应 |
| 媒体流式 | 模型路径追加 `/stream`，SSE 数据依模型定义 | 只有 schema 声明支持的模型可用，普通提交里加 `stream=true` 不等于流式 |
| LLM | `https://llm.wavespeed.ai/v1`，提供 Chat Completions、Responses，另有 Anthropic Messages | 应按第三方工具使用的端点选择协议和模型 |
| OpenAI 图片平台 | 本轮官方媒体文档没有提供统一替换合同 | HiSpeed 需要维护和验证自己的 OpenAI Images 映射，不能仅靠媒体路径兼容推定通过 |

前四行依据官方对应协议说明。媒体 SSE 的事件负载可能为增量音频，保活注释也有独立语义。LLM 兼容文档明确提示模型的可选字段存在差异。[结果查询](https://wavespeed.ai/docs/get-result) · [同步](https://wavespeed.ai/docs/sync-mode) · [流式](https://wavespeed.ai/docs/how-to-use-streaming) · [LLM](https://wavespeed.ai/docs/llm-service-overview)

模型目录返回 `model_id`、`name`、`type`、`base_price`、`api_schema.api_schemas[]`。其中端点描述包含 `method`、`server`、`api_path` 和 `request_schema`，后者带 properties、required、enum、default、minimum、maximum。目录是程序可以消费的执行合同，单独的模型名列表不足以指导动态表单或参数映射。[目录 API](https://wavespeed.ai/docs/list-models)

## 固定 SDK 源码合同

| 客户端 | 本轮固定提交 | 可配置服务根地址 | 实际追加路径 |
| --- | --- | --- | --- |
| Python | `b12c6ee3b6342ba21919b5f76833305e94e0d0e7` | `Client(api_key=..., base_url=...)`，仅去掉结尾 `/` | `/api/v3/{model}`、`/api/v3/predictions/{id}/result` |
| JavaScript | `cd18bbe087db1d33d2cbc059df406a4131baa3b1` | `new Client(key, {baseUrl: ...})` | 同上 |

官方 SDK 接收的 base 是服务根地址，输入已经带 `/api/v3` 的地址会重复拼接。HiSpeed 若将兼容根设为 `/api/compat/wavespeed`，应同时支持 SDK 自动追加后形成的 `/api/compat/wavespeed/api/v3`，并让目录和 `urls.get` 生成同一地址体系。[Python Client](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/api/client.py#L88-L111) · [JavaScript Client](https://github.com/WaveSpeedAI/wavespeed-javascript/blob/cd18bbe087db1d33d2cbc059df406a4131baa3b1/src/api/client.ts#L307-L342)

这两个固定版本的 `run` 默认轮询间隔为 1 秒，通常没有整体等待上限。默认 GET、异步提交、上传单请求读取或活动超时分别为 30、60、120 秒。任务替换重试默认 0，结果查询连接重试默认 5。提交 POST 只发一次。Python 使用 requests 顶层调用，不能据此推定其跨请求复用长连接。[Python 配置](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/config.py#L20-L55) · [Python 执行](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/api/client.py#L164-L226) · [JavaScript 配置](https://github.com/WaveSpeedAI/wavespeed-javascript/blob/cd18bbe087db1d33d2cbc059df406a4131baa3b1/src/config.ts#L28-L66)

查询返回 `completed` 才读取 outputs，`failed`、`cancelled`、`timeout`、`deleted` 都应停止等待。SDK 中已进入任务级重试的判断只针对任务确认报告的部分瞬时错误，提交响应不确定、轮询耗尽或客户端等待超时都不能转化为新 POST。[Python 等待和重试](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/api/client.py#L328-L389) · [JavaScript 等待和重试](https://github.com/WaveSpeedAI/wavespeed-javascript/blob/cd18bbe087db1d33d2cbc059df406a4131baa3b1/src/api/client.ts#L566-L616)

Python 的公开方法有 `run`、`run_no_throw`、`get_result`、`upload`，提交和等待函数为私有 `_submit`、`_wait`。JavaScript 的提交、查询和等待同样在私有实现内。若集成必须在提交后立刻持久化 prediction ID，应使用公开 REST 提交取得 ID，再用 Python `get_result` 或 REST 查询，避免示例依赖不存在的 public submit/wait。[Python API](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/api/client.py#L232-L250) · [JS API](https://github.com/WaveSpeedAI/wavespeed-javascript/blob/cd18bbe087db1d33d2cbc059df406a4131baa3b1/src/api/client.ts#L378-L383)

## 上传必须能走完整个 SDK 调用

官方 SDK 发 `POST /api/v3/media/uploads`，请求为 `filename`、精确字节数 `size` 和可选 `content_type`。要求 HTTP 200 和顶层 `code=200`。响应必须包含 `data.upload.method=PUT`、`data.upload.url`、`data.upload.headers` 与 `data.download_url`。随后按原样返回的 URL 和 headers PUT 原始字节，任何 2xx 都算上传成功，最后直接返回 download_url。两套 SDK 均没有额外的 complete API 调用。[Python upload](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/api/client.py#L637-L714) · [JavaScript upload](https://github.com/WaveSpeedAI/wavespeed-javascript/blob/cd18bbe087db1d33d2cbc059df406a4131baa3b1/src/api/client.ts#L1001-L1077)

官方上传上限为 200 MiB。文件字节直达存储，绕开 API 网关，临时上传 URL 不可自行重写，PUT 不携带平台 Key。返回的 download_url 在 PUT 成功后即可用于模型输入。HiSpeed 的上传完成校验若需要独立 complete，应在兼容 URL 的首次读取或模型输入解析时确认，仍需校验真实对象、大小、格式和应用归属。[上传文档](https://wavespeed.ai/docs/upload-files-api)

## 耗时与恢复策略

默认异步提交先迅速返回任务 ID，后续通过轮询或 Webhook 接收结果。同步模式是单请求尝试，等待窗口结束可能得到 HTTP 200、`data.status=processing`、任务错误码 `5004`，而任务仍在运行且可能计费。因此要记录 ID 和 result URL，不能把客户端等待超时视为取消或自动创建替代任务。[同步模式](https://wavespeed.ai/docs/sync-mode)

应分别测量接入与鉴权、报价、排队、供应商执行、供应商状态发现、结果下载与存储、最后返回客户端的耗时。上述分段是 HiSpeed 的工程验收建议。媒体 API 的早返回降低提交响应时间，最终成图时间还取决于模型和供应商。对长任务增加轮询频次只会减少完成状态发现的等待并增加查询负载，无法由此证明推理变快。[官方异步/同步选择](https://wavespeed.ai/docs/sync-mode)

官方 GET 示例建议至少间隔 2 秒，对网络故障、429 和部分 5xx 使用退避并尊重 Retry-After。普通 4xx 应修正请求。每次 HTTP 请求有独立超时，整体等待截止时保存原 ID。对提交结果不确定的 POST，应先检查历史，已有 ID 时续查该任务。[查询](https://wavespeed.ai/docs/get-result) · [重试与超时](https://wavespeed.ai/docs/errors-retries-timeouts)

URL 是媒体默认输出。Base64 会逐个下载并编码文件，文件超过 64 MiB 或不可获取时保留 URL，完成超过 24 小时后的结果查询也返回 URL。文档描述同一任务最多一个并行转换、每小时 5 次，超限返回 429 和 Retry-After。HiSpeed 应避免让状态检查反复下载和编码结果，客户端成功取得 Base64 后保存文件。[Base64 行为](https://wavespeed.ai/docs/base64-output)

LLM 可以在首段内容前发送保活。非流式响应允许 JSON 前空白，HTTP 200 后的失败在 body.error 中表达。流式要忽略 SSE 注释、识别 error 和 finish_reason=error，保活没有改变客户端总截止时间。这是可靠长响应设计，不能将保活首字节当作模型首 token。[LLM 长响应](https://wavespeed.ai/docs/llm-service-quick-start)

## 主流平台接入的具体边界

| 平台或工具 | 本轮确认 | HiSpeed 验收方式 |
| --- | --- | --- |
| Python / JS WaveSpeed SDK | 服务根 URL 可配置，路径与上传协议固定 | 使用固定版本 SDK 实际执行 submit/poll/upload，断言原任务和返回格式 |
| n8n 通用 HTTP 节点 | 用户可构造 HTTP 请求 | 导入带 HiSpeed URL、模型和 headers 的工作流，检查提交、查询、下载 |
| 官方 WaveSpeed n8n 专用节点 | 当前凭据仅 apiKey，BASE_URL 固定 WaveSpeed 域名 | 需要可配置地址的适配节点或通用 HTTP 工作流 |
| 官方 WaveSpeed ComfyUI 专用节点 | Client 构造仅 api_key，BASE_URL 固定 WaveSpeed 域名 | 需要相应适配插件或可配置 API 节点 |
| 通用 OpenAI 图片客户端 | 与原生预测是不同请求合同 | 独立验证模型发现、最小生成、显式选项、Base64/URL、错误及重试 |

n8n 当前官方仓库为 `WaveSpeedAI/n8n-nodes-wavespeed`，提交 `6c831a773485a793043a2c693d329f5e2af9005d`。凭据测试调用 `/api/v3/balance`，普通生成由 GenericFunctions 的固定 BASE_URL 发往媒体路径。旧仓库 `wavespeed-n8n` 已归档，不能据此判断现行集成停止维护。[当前凭据](https://github.com/WaveSpeedAI/n8n-nodes-wavespeed/blob/6c831a773485a793043a2c693d329f5e2af9005d/credentials/WavespeedApi.credentials.ts) · [当前请求实现](https://github.com/WaveSpeedAI/n8n-nodes-wavespeed/blob/6c831a773485a793043a2c693d329f5e2af9005d/nodes/WaveSpeed/GenericFunctions.ts) · [官方安装说明](https://wavespeed.ai/docs/n8n-integration)

ComfyUI 提交 `badb0bd6f58ca5e874da422efc1d1af772f8cb0e` 在类上固定服务根。它使用 requests.Session 连接池，状态查询独立 session 并显式重试，等待默认每 5 秒查询。界面支持取消等待和按原任务 ID 恢复，下载只在连线需要对应媒体输出时发生。可借鉴连接复用与延迟下载，在 HiSpeed 插件里公开服务 URL 设置。[ComfyUI Client](https://github.com/WaveSpeedAI/wavespeed-comfyui/blob/badb0bd6f58ca5e874da422efc1d1af772f8cb0e/py/wavespeed_api/client.py#L34-L94) · [等待函数](https://github.com/WaveSpeedAI/wavespeed-comfyui/blob/badb0bd6f58ca5e874da422efc1d1af772f8cb0e/py/wavespeed_api/client.py#L203-L274) · [集成说明](https://wavespeed.ai/docs/comfyui-integration)

## 文档与源码差异

| 议题 | 当前官方文档 | 固定源码 | HiSpeed 采用方式 |
| --- | --- | --- | --- |
| 轮询间隔 | REST 与 SDK 指南建议至少 2 秒 | Python、JS 的 run 默认仍为 1 秒 | 示例显式配置 2 秒，保持 SDK 的实际合同测试 |
| 查询重试 | 建议指数退避与 Retry-After | 两 SDK 当前代码使用基数乘尝试次数的线性退避，本轮未见解析 Retry-After | HiSpeed SDK 按明确策略实现并测试，保留该差异说明 |
| 同步覆盖范围 | 当前同步指南称全模型全局参数 | SDK README 仍有部分模型不支持的提示 | 以服务能力目录和具体接口验证为准，客户端需兼容处理中超时 |

上述差异来自当前文档与本轮固定源码的直接比较，官方文档会继续变化。[Python 指南](https://wavespeed.ai/docs/python-sdk) · [JS 指南](https://wavespeed.ai/docs/javascript-sdk) · [Python 退避源码](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/src/wavespeed/api/client.py#L277-L325) · [JS 退避源码](https://github.com/WaveSpeedAI/wavespeed-javascript/blob/cd18bbe087db1d33d2cbc059df406a4131baa3b1/src/api/client.ts#L471-L530) · [Python README](https://github.com/WaveSpeedAI/wavespeed-python/blob/b12c6ee3b6342ba21919b5f76833305e94e0d0e7/README.md)

错误也分层。顶层 `{code,message,data}` 的 code 与任务结果内 code 含义不同，任务失败可有 `status=failed` 和 1401 等执行错误；报价失败可在 HTTP 400 内返回 4005。客户端应同时检查 HTTP、envelope 和 task 状态，保留可恢复 ID。[错误码](https://wavespeed.ai/docs/error-codes)

## HiSpeed 的优先验收项

1. 将模型目录、动态参数表单、生成示例、协议能力声明统一到发布定义，声明每个模型的协议路径和输入格式，给出可复制的 SDK 服务根。
2. 对 OpenAI Images、WaveSpeed 原生媒体和 HiSpeed 原生任务建立独立合同测试，共享鉴权、任务、账务和结果存储。显式模型专用参数按能力校验。
3. 让 SDK 的 upload 返回地址能够直接用于媒体输入，完成真实对象校验，覆盖图片、视频、音频和多素材。
4. 先打通一次提交、可恢复 ID、安全查询重试和输出 URL 下载，再对排队、供应商执行、状态发现、下载与编码做分段测量。
5. 对用户平台和主流平台逐项记录已验证的版本、协议、模型、输出格式与限制。专用节点的固定域名需要客户端适配。

以上是基于一手合同的实施建议。实现结果、测试计数、线上测量和发布状态应记录在对应修复的验收说明中。
