# 枭毅 API MiniMax H3

AIEND 通过 `osprey` 服务商适配器接入枭毅 API 的 MiniMax H3，覆盖：

- 文生视频：`https://ai.ospreyai.cn/docs/api/video/minimax-h3-t2v.html`
- 图生视频：`https://ai.ospreyai.cn/docs/api/video/minimax-h3-i2v.html`
- 参考生视频：`https://ai.ospreyai.cn/docs/api/video/minimax-h3-r2v.html`

适配器使用枭毅网关的异步 H3 V2 接口：`POST /v2/video_generation` 提交任务，随后轮询 `GET /v2/query/video_generation/{task_id}`。图像、视频和音频素材会按平台统一请求中的 `first_frame`、`last_frame`、`reference_image`、`reference_video` 和 `reference_audio` 角色转换为枭毅 `content` 项。

## 配置

在 AIEND 环境配置：

```dotenv
OSPREY_ENDPOINT=https://open.ospreyai.cn
OSPREY_API_KEY=sk-...
OSPREY_MINIMAX_H3_MODEL=MiniMax-H3
OSPREY_POLL_TIMEOUT_SECONDS=1800
```

不要把真实 API Key 写入仓库。`lab/postgresql/manual/20261123_osprey_minimax_h3.sql` 会以停用状态创建 `osprey` 服务商和 `osprey-minimax-h3` 模型，执行后需要在管理后台启用服务商、模型，并在 MiniMax H3 的服务商策略中选择枭毅 API。

管理后台的 MiniMax H3 路由会同时显示 `osprey`、官方 MiniMax、RayiX、腾讯 TokenHub 和 FullCup（若对应目录已安装）；保存策略后，新任务按首选服务商执行，已提交任务继续使用原服务商。
