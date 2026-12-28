# Node.js SDK

需要 Node.js 20 或更新版本。当前版本随仓库交付，尚未发布到 npm。
在项目仓库根目录执行 `npm install ./sdks/javascript`；其他项目请使用实际的本地绝对路径。
TypeScript 项目还需要 `@types/node`。

在控制台取得 API Key、Base URL、已发布模型名，通过环境变量传入服务端。
Key 不能放入浏览器代码。Base URL 可填写站点源地址或完整的 `/api/open/v1` 地址。

```js
import { HiDataClient } from '@hidata/sdk';
import { randomUUID } from 'node:crypto';

const client = new HiDataClient({
  apiKey: process.env.HIDATA_API_KEY,
  baseUrl: process.env.HIDATA_BASE_URL,
});
console.log((await client.models()).items);
const request = {
  model: process.env.HIDATA_IMAGE_MODEL,
  prompt: '在浅灰背景上拍摄一只陶瓷杯',
};
const { quoted_points } = await client.quote(request);
// 业务系统应在提交前持久保存这个键，连接超时后使用同键、同参数再次提交。
const idempotencyKey = randomUUID();
const accepted = await client.generate({ ...request, max_points: quoted_points }, { idempotencyKey });
const completed = await client.wait(accepted, { timeoutMs: 300_000 });
for (const output of completed.outputs) {
  await client.downloadOutput(output, `./results/${completed.task_id}-${output.file_id}.png`);
}
```

语音使用后台发布的语音模型名和参数。后台已设置默认音色时可直接提交文字；具体字段以 `getModel()` 返回的 `parameters` 和 `defaults` 为准。

```js
const audio = await client.generate({
  model: process.env.HIDATA_AUDIO_MODEL,
  prompt: '欢迎使用模型服务。',
});
const finished = await client.wait(audio);
for (const output of finished.outputs) {
  await client.downloadOutput(output, `./results/${output.file_id}.mp3`);
}
```

带首帧的视频先上传私有素材。模型支持的素材角色、数量和媒体类型见 `getModel().file_inputs`。

```js
const image = await client.uploadFile('./first-frame.png');
const video = await client.generate({
  model: process.env.HIDATA_VIDEO_MODEL,
  prompt: '镜头缓慢向前推进',
  input_files: [{ file_id: image.file_id, role: 'first_frame' }],
});
const finished = await client.wait(video, { timeoutMs: 900_000 });
for (const output of finished.outputs) {
  await client.downloadOutput(output, `./results/${output.file_id}.mp4`);
}
```

媒体示例后缀对应所选模型的实际输出格式。PCM 等原始音频应使用 `.pcm`，需要应用根据模型配置的采样率、声道和编码方式解码。

`generate()` 在单次调用内复用同一份 JSON 和幂等键，自动重试连接错误及 HTTP 429/502/503/504，默认最多重试两次。优先遵循 `Retry-After` 秒数或 HTTP 日期，等待时也遵循成功响应的轮询间隔提示。上传不自动重试，避免重复文件。每次请求默认总时限 30 秒，`wait()` 的总时限同时覆盖请求、重试和轮询间隔。等待超时不会取消任务，可继续按 `task_id` 查询。失败或取消抛出 `GenerationError`，其 `.task` 保留完整结果；接口错误为 `ApiError`，包含 `statusCode`、`code`、`requestId` 和 `retryAfterMs`。生成请求失败时，SDK 异常保留 `idempotencyKey` 供恢复。

SDK 按配置的源站构造查询地址，拒绝跳转及跨站下载。结果下载使用同一个 API Key，只接受模型服务媒体端点；字节流完整写入临时文件后原子替换目标文件，失败不会覆盖现有结果。调用方传入的 `signal` 可中止请求和等待。

## 接收 Webhook

在控制台为接入应用设置公开 HTTPS 回调地址并保存一次展示的独立签名密钥。先验证原始请求字节，再解析和处理内容。框架需要关闭提前解析 JSON，或保留原始 `Buffer`。

```js
import { verifyWebhook } from '@hidata/sdk';

// rawBody: Buffer；headers: Node 请求头或 Headers；在路由中捕获验签错误并返回 400。
const event = verifyWebhook(rawBody, headers, process.env.HIDATA_WEBHOOK_SECRET);
// 业务数据库以 event.event_id 建唯一约束，在同一事务内记录并处理事件。
// 已处理的重复事件也返回 2xx。快速入队后返回 204，耗时操作交给后台。
await persistAndEnqueueOnce(event.event_id, event);
```

`verifyWebhook` 校验 `webhook-id`、`webhook-timestamp`、`webhook-signature`，默认容许时间偏差 300 秒，支持轮换期的多个 `v1` 签名，并核对 JSON 中的 `event_id`。使用 [Standard Webhooks v1](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) 的 HMAC-SHA256 签名。验签不替代数据库去重。

事件包括 `generation.succeeded`、`generation.failed`、`generation.cancelled`；`data` 含 `task_id`、`model`、`status`、积分及输出文件。投递至少一次，可能重复或延迟。回调传输不携带客户 API Key，查询和下载仍使用客户 Key。未收到回调时按 `getGeneration(task_id)` 恢复。密钥轮换前已受理任务使用原密钥，接收端需保留旧密钥至在途任务和投递排空。

在 SDK 目录执行 `npm test` 运行本地 HTTP 协议测试；测试不会调用真实供应商。
