# HiSpeed 聊天与流式供应商合同核查

核查日期为 2026-12-08，Asia/Shanghai。现有 runtime 供应商的公开服务根为 `https://wxs.token6688.com`。本轮只从本地私有目录提取服务根、公开模型标识和能力字段，未解密或输出供应商凭据。执行了公开 OpenAPI、公开模型目录和网页文档读取，没有发起生成、付费或鉴权账户查询。

本轮公开 OpenAPI 原始响应的 SHA-256 为 `c8c358cef177ef84d18ad58c9aadce8d97a66662156f9fb7cedb1556ee2860ba`。公开模型目录响应含 159 项，SHA-256 为 `5aa459ec56b007575a0b4118a8661c9711e889802a6070e75dcf08ef9451e198`，其中时间戳可能导致后续哈希改变。网页正文需要浏览器脚本加载，API 文档说明与 OpenAPI 同源，因此本轮以实际取得的公开 OpenAPI 文本为主。[OpenAPI](https://wxs.token6688.com/openapi.json) · [逻辑模型目录](https://wxs.token6688.com/v1/logical-models)

## 已确认的聊天协议

| 入口 | 请求 | 非流式结果 | 流式结果 |
| --- | --- | --- | --- |
| `/v1/chat/completions` | model、messages，模型可选字段和 tools，stream 可选 | chat.completion，choices[].message，usage | chat.completion.chunk，choices[].delta，结束标记 `[DONE]` |
| `/v1/responses` | model、input，可带 instructions、tools、stream | response 对象，output，usage | response.created、response.output_text.delta、response.completed 等事件 |
| `/v1/messages` | model、max_tokens、messages，可带 system、tools、thinking、stream | message，content 块，stop_reason，usage | message_start、content_block_start/delta/stop、message_delta、message_stop |
| `/api/v1/model-runtime/invoke` | model_id、modality=chat、params，聊天内容在 params.messages | 默认同步，可用 async=true 获得任务号 | 文档声明 stream=true 可流式，OpenAPI 请求 schema 未展开该字段与具体事件信封 |

三个扁平协议都在供应商公开 API 文档内。Messages 同时接受 Bearer 和 x-api-key。Responses 支持 previous_response_id，网关会话保留两小时，过期时需补全历史。Responses 的原生通道和翻译通道对可选字段有差异，不能将 Chat 支持自动视为完整 Responses 或 Messages 行为已验收。[Chat](https://wxs.token6688.com/api-docs/endpoints/chat_completions) · [Responses](https://wxs.token6688.com/api-docs/endpoints/responses) · [Messages](https://wxs.token6688.com/api-docs/endpoints/anthropic_messages) · [Runtime](https://wxs.token6688.com/api-docs/endpoints/model_runtime_invoke)

Chat 视觉输入使用 messages[].content 的 image_url，可为公网 URL 或 data URI。纯文本模型带图返回 400。顶层 attachments 可交由网关按媒体类型合并到最后一条 user 消息。reasoning_content 在非流式消息和流式 delta 中分别返回。调度 strategy 在该接口请求体内，文档明确该入口不读 X-Schedule-Strategy 头。[Chat 合同](https://wxs.token6688.com/api-docs/endpoints/chat_completions)

公开模型目录中 DeepSeek V4 Flash 声明 text，thinking 的枚举为字符串 true/false。GPT 6.2 Sol 声明 text 和 vision，reasoning_effort 有 low、medium、high、xhigh，联网搜索依赖 Responses 通道。Qwen 的部分卡片要求显式 false 关闭思考。能力和参数应按单张卡读取，不能为所有模型统一注入相同思考、视觉或工具设置。[公开参数卡](https://wxs.token6688.com/v1/logical-models)

## 费用回执与持久恢复

Chat 非流式回执在 usage 中包含 cost_rmb、cost_currency、balance_rmb，另有成本响应头。流式没有这些费用响应头，供应商会在 `[DONE]` 前多发一帧 choices 为空的 usage chunk，包含相同费用字段。流中途失败不发费用帧，费用字段只在结算成功后出现。将字段缺失当成零成本会误记账。[Chat 回执](https://wxs.token6688.com/api-docs/endpoints/chat_completions) · [计费公共说明](https://wxs.token6688.com/openapi.json)

| 情形 | 当前证据 | HiSpeed 应记录的状态 |
| --- | --- | --- |
| 完整收到 Chat SSE、终止帧及有效费用帧 | 有已结算的成本依据 | 保存原始回执、文本/工具结果、真实用量并结算一次 |
| 客户端断开，后台消费者继续收完上游 | 可以继续获得同次调用费用帧 | 后台消费者和客户端连接分离，保留任务号供恢复读取 |
| 后台进程重启、上游流断开、费用帧缺失 | 可能已付费，当前文档未给恢复保证 | 持久标为待核账，保留冻结及供应商请求标识，避免再发生成 |
| runtime 异步 chat 返回 task_id | 文档确认可查 `/v1/tasks/{task_id}` | 按 is_final 判断结束并读取同一任务回执 |
| async=true 与 stream=true 同时传 | 没有公开定义优先级及是否创建可查任务 | 需供应商明确合同或受控验证后再采用 |

runtime async chat 是可恢复任务路径，Chat SSE 是增量输出路径。当前公开材料没有承诺 SSE 的 chatcmpl ID 等于异步 tasks ID，也没有承诺流式响应有 X-Task-Id。每次响应的 X-Request-Id 应持久保存用于排障。[Runtime](https://wxs.token6688.com/api-docs/endpoints/model_runtime_invoke) · [任务状态](https://wxs.token6688.com/api-docs/endpoints/task_status)

`GET /v1/skills/usage` 是账户流水，支持按日期、type、key_id 和 cursor 分页，包含 request_id、api_key_id、模型与带符号的 cost.credits。扣费为负数，退款为正数，模型净成本需要识别 usage、refund、unfreeze。文档没有 request_id 查询参数，也没有明确保证流水 request_id 与响应头 X-Request-Id 为同一值。确认关联规则后可以用该路径核账。本轮未访问真实账户流水。[流水 API](https://wxs.token6688.com/api-docs/endpoints/usage)

公开 OpenAPI 没有按 client_request_id 查询任务、列任务或恢复已中断 Chat SSE 的端点。防重复提交说明对 runtime invoke 明确列出图片、视频、音频，未明确列出 chat 流式，扁平 Chat、Responses、Messages 也没有可据此依赖的生成幂等保证。支持 Idempotency-Key 的假设需要供应商确认。已有平台幂等应继续在 HiSpeed 自身生效，避免用户重试创建第二个任务。[防重说明](https://wxs.token6688.com/openapi.json)

## 估价、免费检查与速度参数

估价使用 `POST /v1/pricing-estimate`，请求 model、modality、params，可 include_all_channels=true。effective_total_rmb 为当前线路估价，max_effective_total_rmb 为备选线路上界，required_freeze_rmb 是异步冻结上界，聊天按用量后付，不返回该冻结字段。按 token 模型的代表用量报价不能当作固定每次成本，最终以供应商回执结算。[实时估价](https://wxs.token6688.com/api-docs/endpoints/pricing_estimate)

`POST /api/v1/model-runtime/dry-run` 接受与 invoke 一样的信封，只校验参数和路由，不打模型、不冻结、不计费，权限与正式调用相同。该路径在 invoke 文档中明确存在，但当前 OpenAPI paths 没有单独展开其请求和响应 schema。本轮没有拿供应商凭据执行 dry-run。[免费路由检查](https://wxs.token6688.com/api-docs/endpoints/model_runtime_invoke)

公开价格卡的 token 费率为 user_price_per_million_input_rmb 和 output_rmb，实时账号价格需带 Key。bulk pricing 支持 private 缓存、ETag 和五分钟有效期，不适合跨账号共用。估价必须包含实际 messages、工具、附件和输出上界。现有 HiSpeed runtime 为文本输入构造保守字节 token 上界，后续完整会话应据全部消息计入预留。[批量价格](https://wxs.token6688.com/api-docs/endpoints/bulk_pricing) · [单模型费率](https://wxs.token6688.com/api-docs/endpoints/model_pricing)

速度优先策略 latency_first 可能选择更贵线路，公共说明称它没有价格上限。适配层若公开选择该策略，应同时核对报价和任务预算。供应商异步指南要求至少五秒轮询并逐步放宽，任务可能持续较长，异步响应快并不代表模型已完成。[调度与异步公共说明](https://wxs.token6688.com/openapi.json)

## 图片编辑与图片流式的区别

供应商 `/v1/images/edits` 支持 multipart 文件与 JSON URL/data URI，结果沿用图片生成路径，响应包含 URL，原图 original_url 只在保留了原字节时存在。url 可能是 q95 JPEG 派生图。response_format 被接受但不会令正常响应改成 Base64。mask 是否生效取决于模型，不能由接口接收成功推定效果。[图片编辑](https://wxs.token6688.com/api-docs/endpoints/images_edits) · [图片生成](https://wxs.token6688.com/api-docs/endpoints/images_sync)

供应商图片同步端点描述的是约五秒后发送 JSON 空白保活，未声明中间预览 SSE。runtime 图片是异步任务。当前证据支持在任务完成后取得图片，未证明供应商能持续返回 partial_image。若 HiSpeed 提供完成事件模式，应准确声明只返回最终图片，partial_images 默认零，并保留任务恢复和错误事件。

OpenAI Images 自身的流式事件有独立标准。生成事件为 image_generation.partial_image、image_generation.completed，编辑为 image_edit.partial_image、image_edit.completed。事件带 b64_json、created_at、size、quality、background、output_format，partial 另有 partial_image_index，GPT 图片最终事件还带 token usage。应使用上游实际返回的用量与实际输出信息，避免把账务金额伪装成 token 数。[生成事件](https://developers.openai.com/api/reference/resources/images/generation-streaming-events) · [编辑事件](https://developers.openai.com/api/reference/resources/images/edit-streaming-events)

## 调查开始时 HiSpeed 的实现约束

当前 `open_runtime_protocol.runtime_payload` 将 chat 转换为单条 user 并强制 async=true。公开参数编译只增加 max_tokens 与 temperature 等模型参数，尚无完整对话消息协议。当前 `open_runtime_controller.runtime_job` 通过异步 task 查询取得 billing.actual_cost_credits，供应商成本写入 provider_cost_cny，任务链路没有 SSE 帧转发实现。现有 `_request` 汇总 JSON，读取过程设有二十秒与大小上限，不能直接用于长时间 SSE。[runtime 参数](../../applications/hidata_backend/shared/providers/open_runtime_protocol.py) · [runtime 执行](../../applications/hidata_aiend/src/controller/open_runtime_controller.py) · [上游 JSON 请求](../../applications/hidata_aiend/src/controller/open_media_controller.py)

后续商业化验收应分别覆盖完整会话、工具调用、实际增量、慢首字、客户端断开、上游中断、进程重启、末尾成本帧缺失、同任务重放及恢复对账。真正的 Chat 流式需要持久消费者，在客户断开后继续收取本次上游结果，保存费用帧并完成唯一结算。供应商恢复关联合同确认之前，流中断任务应持久待核账，并在运营端提供处理入口。

本文确认公开供应商支持真实 Chat SSE、Responses 和 Messages，当前 HiSpeed 完成这些接口仍需实现与测试。未执行供应商付费聊天、图片生成、图片编辑或增量流验收，公开文档支持度不等于当前凭据和模型实测通过。

## 本轮实测补充

实现及验收结果见 [聊天、图像编辑与流式发布记录](../../deploy/releases/20261208-hispeed-chat-media/README.md)。真实供应商 Chat SSE 把 token 用量放在 finish chunk，把费用放在另一帧 choices=[] 的 usage 中；两帧必须合并，不能用费用帧覆盖 token 用量。真实 runtime 图片编辑要求顶层 `attachments` 放源图 URL，即使模型卡同时将素材字段命名为 `params.images`。本轮免费 dry-run 曾返回 `operation=edit requires attachments[0] (source image)`，补齐信封后正式编辑成功。公开 [runtime OpenAPI](https://wxs.token6688.com/openapi.json) 的 attachments 定义也声明为参考图公网 URL 数组。

WaveSpeed 的公开网页提供统一 Key、SDK 与独立 OpenAI LLM 基址示例，适合作为接入合同参照；网页中的速度和成功率是该平台自身陈述，不能用作 HiSpeed 的性能验收。[WaveSpeed 官方页面](https://wavespeed.ai/zh-CN)
