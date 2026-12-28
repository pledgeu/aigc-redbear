# 本地 Grok 图片与视频

在本地 AIEND 配置 `APIYI_GROK_OFFICIAL_KEY`（GrokOfficial 分组，按量计费）和 `APIYI_GROK_REVERSE_KEY`（Grok_imagine_Reverse 分组）。未单独配置时沿用 `APIYI_API_KEY`。WaveSpeed 使用现有的 WaveSpeed 服务端令牌。

在已初始化的本地开发数据库执行 `.dev/venv/bin/python -m scripts.register_grok_channels --apply`。注册程序保留已有模型价格和启停状态，把原 xAI 的三个模型编码转给 API易，为新模型建立本地测试价格。新建的六个家族策略默认优先 API易。重复执行保留管理员保存的策略。正式定价需按业务设置。

在「模型管理」中选择对应的 Grok 家族，勾选允许调用的服务商，选择优先调用并保存。画布读取启用模型目录后展示可用模式。已有任务按提交时选定的服务商查询结果。

| 画布模式 | API易 | WaveSpeed |
| --- | --- | --- |
| 文生图 | 标准、Quality、2.0 | 标准、Quality、2.0 |
| 图片编辑与融合 | 标准、Quality，最多4张参考图 | 标准1张、Quality 和 2.0 最多3张 |
| 文生视频、首帧图生视频 | 标准、1.5、1.5 Lite | 标准、1.5 |
| 多图参考生视频 | — | 标准、1.5，最多7张 |
| 源视频编辑、延长 | — | Grok Video，编辑最多处理前8秒，延长可选6或10秒 |

图片编辑通过 multipart 上传。API易 视频任务按返回的 ID 轮询，完成后服务端鉴权下载 MP4，再保存到 本站。审核拦截属于已受理任务，不能再次提交到备用渠道。

接口依据见 [API易文生图](https://docs.apiyi.com/api-capabilities/grok-imagine-image-official/text-to-image)、[API易图片编辑](https://docs.apiyi.com/api-capabilities/grok-imagine-image/image-edit)、[API易视频](https://docs.apiyi.com/api-capabilities/grok-imagine-video/video-generation)、[WaveSpeed 视频编辑](https://wavespeed.ai/docs/docs-api/x-ai/x-ai-grok-imagine-video-edit-video) 和 [视频延长](https://wavespeed.ai/docs/docs-api/x-ai/x-ai-grok-imagine-video-video-extend)。
