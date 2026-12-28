# API易图片通道

五类模型沿用现有产品 code，每类包含文生图和参考图编辑，共十条 API易路由。

| 本站 模型 | API易模型（可通过环境变量覆盖） |
| --- | --- |
| Image2 | gpt-image-2 |
| Image2.5 | gpt-image-2.5-flare |
| Nano Banana 2 | gemini-3.1-flash-image-preview |
| Nano Banana Pro | gemini-3-pro-image-preview |
| Nano Banana 2.1 | gemini-nano-banana-2.1 |

## 配置与启用

1. 在 `applications/hidata_aiend/.env` 设置 `APIYI_API_KEY=`，填入 API易 token 页面中名称为 **hidata** 的令牌。模板在同目录 `.env.example`；密钥不进入前端、模型数据库或 Git。
2. 默认根地址 `https://api.apiyi.com`；模型覆盖变量见 `.env.example` 的 `APIYI_*_MODEL`。
3. 更新 AIEND、Common Backend、Canvas 前端后，执行 `lab/postgresql/manual/20261104_apiyi_images.sql`。脚本将现有十条模型记录切换至 API易，不改变模型 ID、状态、价格、模块定价或用户权限；Image2 / 2.5 家族策略同步切换至 API易。现有模型缺失时脚本中止。
4. 刷新 Canvas 模型目录。Image2 / 2.5 在“参数 → 生成质量”中提供 low、medium 和原有 high；选择会随节点保存并传到供应商。Nano Banana 不显示质量参数。

直接调用 AIEND 可使用 `apiyi/<现有模型code>`；未指定 provider 的调用可用模板中 `*_PROVIDER=apiyi` 切换。数据库驱动的 Canvas 请求应执行目录 SQL，不能仅靠这些环境变量切换。

旧供应商适配器保留。回退需把这十条目录记录的 provider_id 恢复为 wavespeed，并将 image2/image2.5 家族策略恢复到切换前备份；随后刷新目录。不要在有未完成任务时切换目录。以上是全量切换说明，不能作为执行授权；2026-11-04 首轮只做本地验证。随后用户明确要求发布，生产修复和 Image2.5 单一家族策略调整见文末验收记录，未执行全量切换脚本。

## 请求行为与定价

Image 系列使用 `/v1/images/generations` 与 multipart `/v1/images/edits`；Nano Banana 使用 `/v1beta/models/{model}:generateContent`，参考图由服务端安全下载后内联传输。Gemini 返回格式转换为用户要求的输出格式。

单次供应商请求输出一张，平台原有批量任务逻辑保持不变。同步结果进入现有任务持久化流程；超时、失败或恢复时不自动重发付费 POST。搜索增强选项暂不开放，启用时返回明确错误。

售价沿用现有模型与模块配置，不按 API易上游报价重定价。low / medium 仅改变生成参数，现有计费规则保持原样。现有上游成本元数据尚未替换为 API易实际账单；真实成本以供应商账单为准。

## 核对资料

- [API易 Image2 双通道说明](https://help.apiyi.com/en/apiyi-launches-gpt-image-2-dual-model-official-reverse-en.html)
- [API易 Image2.5 quality 说明](https://help.apiyi.com/en/gpt-image-2-5-color-stripes-noise-quality-fix-en.html)
- [API易 Nano Banana 2 / Pro 接口](https://help.apiyi.com/nano-banana-2-api-error-fix-generatecontent-guide.html)
- [API易 Nano Banana 2.1 接口](https://help.apiyi.com/en/nano-banana-2-1-improvements-vs-nano-banana-pro-en.html)

自动化测试覆盖十条路由、参考图载荷、质量透传、返回结果、认证头、空密钥和超时不重试。

## 本地图生图验证（2026-11-04）

本地代理 DNS 会返回非公网代理地址，原参考图下载器因此在请求供应商之前拒绝下载。
新增 `APIYI_REFERENCE_HOSTS`，填写明确可信的素材存储域名（不含协议、路径；多个域名用逗号分隔）。
这些域名使用支持系统代理的 HTTPS 下载，仍校验 TLS、禁止重定向、限制20MB和30秒，不携带 API Key；其余地址继续使用公网地址校验。
在私有环境中配置本站的 OSS 域名并重启 AIEND。

实测使用公开 Python logo 作为参考图，要求保留标志和文字、将背景改成淡紫色。
Image2 Low 图生图成功返回1024×1024图片，耗时27.71秒，供应商记录70个图片输入token，证明参考图实际传入。
Nano Banana 2 图生图同样成功返回1024×1024图片，耗时18.21秒，供应商记录258个图片输入token；已目视确认两张结果均保留参考标志并修改背景。

可重复执行（每次会产生一次付费请求，不自动重试）：

```sh
APIYI_REFERENCE_HOSTS=www.python.org .dev/venv/bin/python -m scripts.test_apiyi_image_edit \
  --reference-url https://www.python.org/static/community_logos/python-logo.png
```

传 `--model nano-banana-2-image-edit` 可验证 Gemini 原生图生图链路。
后台现有模型目录的绑定与本地 AIEND 测试是两件事：此测试明确使用 `apiyi/…-image-edit`，不切换共享数据库或部署服务器。

## 大图上传与画布交付修复（2026-11-04）

供应商 POST 使用 HTTPX，分别设置连接 10 秒、写入 120 秒、读取 600 秒。
原 requests 的 `(10, 600)` 配置中，10 秒也约束上传时的 socket 写入；大参考图在慢上传时会提前失败。
参考图准备失败、连接未建立会标记为明确未提交；写入/读取中断仍保留提交结果未知，禁止自动重发付费 POST。

商品照片可能使用 MPO 多图 JPEG 容器，即使文件名为 `.jpg` 也含有辅助帧。API易参考图预处理会提取主图、应用 EXIF 方向并编码为单帧 JPEG，同时保留 ICC 色彩配置，转换后继续检查20MB大小上限。
现有尺寸、quality、PNG 格式、参考图内容保持不变。

成功结果的 `provider_metadata.timings` 包括：

| 字段 | 含义 |
| --- | --- |
| `reference_prepare_ms` | 配置检查、参考图下载与载荷准备 |
| `upstream_headers_ms` | 建连、上传、上游处理，直到收到响应头；不能当作纯生成耗时 |
| `response_body_ms` | 收到响应头后读取完整响应体的耗时 |
| `total_ms` | 整个适配器调用与结果解析耗时 |

Canvas 在运行超过 60 秒后进行的完整工作流恢复查询改为后台单次并行读取，不阻塞任务状态轮询。
恢复结果仅匹配原任务，缓存终态供后续轮询使用；状态读取连续失败时仍可用恢复结果完成交付。

Image2.5 文生图示例（一次付费请求，无自动重试）：

```sh
.dev/venv/bin/python -m scripts.test_apiyi_image_edit \
  --model gpt-image-2-5-text-to-image --size 2k --ratio 16:9 --quality medium \
  --prompt 'An orange kitten beside a blue ceramic cup by a window' \
  --output /tmp/hidata-apiyi-image-text.png
```

图生图使用 `--model gpt-image-2-5-image-edit --reference-url HTTPS_URL`；多图可重复传 `--reference-url`。
详细结果与局限见 [本地验收记录](../qa/2026-11-04-apiyi-image25-local.md)。

## 正式发布与结果检查点优化

2026-11-04 经用户要求发布，并在正式 Canvas 验证。检查点基准发现 3.5 MB 左右的 PNG 以 Base64 嵌入 JSON 后，在路由检查点和最终检查点中重复写入、读取数据库，额外耗时约 10 秒。

`provider_result_checkpoint.py` 将大内联图片的完整结果保存到私有 OSS，数据库仅保存小型引用。恢复使用服务端凭据，不依赖过期 URL，并验证用户/任务归属、大小与 SHA-256。OSS 写入失败时保留原内联检查点；不重发付费生成。

最终正式任务 #24400：API易 Image2.5 图生图、2K/medium，27.82 秒完成，2720×1536 PNG，97 积分只扣费一次。适配器 26.081 秒，平台供应商阶段 26.243 秒、媒体保存 57ms，数据库检查点 782 字节。完整响应返回到轮询观察完成约 1.74 秒。

详见 [生产验收记录](../qa/2026-11-04-apiyi-image25-production.md)。历史内联快照兼容；回滚旧读者前必须检查未完成任务是否仍引用新检查点格式。

## Image2.6 本地接入

画布图片节点选择 **Image2.6 → 同时生成 GIF（+40 积分）**。默认只出静图，可在参数设置中选择 PNG、JPEG 或 WebP。勾选 GIF 后，同一任务返回循环 GIF 和首帧的全彩 PNG 封面，在节点工具栏分别下载。首页「功能上新」可预览原创表情样例并打开已配置的画布，用户点击生成才计费。描述主体和动作，例如“蓝色行星保持静止，黄色小卫星绕行一圈”。连接参考图后，画布使用编辑接口。只对勾选 GIF 的任务在图片价上加 40 积分；两份文件按一次模型生成结算。

| 本站 模型编码 | API易端点 |
| --- | --- |
| `gpt-image-2-6-text-to-image` | `/v1/images/generations` |
| `gpt-image-2-6-image-edit` | `/v1/images/edits` |

两条路由共用已有的 `APIYI_API_KEY`，默认型号为 `gpt-image-2.6-flare`。可在 AIEND 的 `APIYI_GPT_IMAGE_2_6_MODEL` 设置 `gpt-image-2.6-sunburst`。使用本地业务数据库时，执行 `lab/postgresql/manual/20261109_apiyi_image26_local.sql` 后刷新模型目录。脚本从本地 Image2.5 对应模式复制基础计价规则供联调使用，前提是两条 Image2.5 记录已有启用的计价配置。正式售价另行配置。

选择 GIF 时，模型在一次请求中绘制 4×4 连续动作分镜。本站 按行切出 16 格，共用从整张分镜采样的调色板，按每格 120 毫秒编码并循环播放。清晰度对应整张分镜，1024×1024 的分镜导出 256×256 的动图。动作和分格质量取决于模型绘制结果。

- 固定网格和从左到右的帧序参考了 [gpt-image-sticker-generator](https://github.com/MeowAI-HK/gpt-image-sticker-generator)。
- 共享调色板参考了 [Anthropic GIF Builder](https://github.com/anthropics/skills/blob/main/skills/slack-gif-creator/core/gif_builder.py)。编码使用 本站 已有的 [Pillow GIF 支持](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#gif)。

在仓库根目录可直接验证 API易，每条命令发起一次付费生成：

```sh
.dev/venv/bin/python -m scripts.test_apiyi_image_edit --model gpt-image-2-6-text-to-image \
  --format gif --prompt '一只小企鹅朝镜头挥手，动作循环' --output /tmp/penguin.gif

.dev/venv/bin/python -m scripts.test_apiyi_image_edit --model gpt-image-2-6-image-edit \
  --reference-url 'https://example.com/your-image.png' --format gif \
  --prompt '保持参考角色外观，让它缓缓点头' --output /tmp/nod.gif
```
