# Canvas 音视频时间裁切：调研与选型

日期：2026-11-12。目标：用户在已有音频/视频节点选择起止秒数，例如把 16 秒视频保留为 0–14.5 秒，生成真实的新媒体文件并回到 Canvas。本文是官方资料及当前源码调研；性能数字不代表 本站 实测，浏览器和生产验证结果应另记 QA。

## 结论

本次采用 **Vue 3 + TypeScript 裁切面板、现有 Mediabunny 1.65.0 在浏览器执行精确时间裁切、现有素材上传与画布保存链路持久化结果**。这是结合当前短素材需求、已有依赖、生产无需新增处理接口所作的工程选择，不是所有视频编辑场景的通用最优方案。

裁切默认重编码（`Conversion.init({ trim: { start, end }, copy: false })`），避免将关键帧吸附或压缩包截断伪装成精确裁切。视频优先输出 H.264/AAC MP4；音频可输出 PCM WAV，避免引入 MP3 编码器。需要按实际素材探测解码与编码支持，并明确报告不支持的格式。长视频、跨浏览器兜底或离线后台任务更适合后续原生 FFmpeg 服务。

## 当前代码证据

- `applications/hidata_frontend/hidata_canvas_frontend/package.json` 已固定 `mediabunny: 1.65.0`，采用 Vue 3、TypeScript、Vite 8。
- `src/features/canvas/model/director-video.ts` 已动态引入 Mediabunny，使用 H.264 编码、`canEncodeVideo` 探测与 `BufferTarget` 输出。
- `src/features/canvas/model/video-merge-controller.ts` 的合并实际调用 `/api/media/merge-videos`，完成后创建新节点并保存；它可作为结果回画布的交互参考，并非现成的浏览器裁切引擎。
- `src/features/canvas/model/media-controller.ts` 已有带认证的下载地址解析与同源媒体流回退；远程 CDN 请求不携带用户凭证。裁切读取应复用同一边界，避免把可播放 URL 等同于可跨域读取字节的 URL。
- `src/features/canvas/api/canvas-api.ts` 的 `uploadMedia` 和 `canvas-page.ts` 的 `uploadMediaFile` 已承载素材上传上下文。输出应沿用返回的持久地址与 file ID，不能把 Blob URL 当作远程保存结果。

以上路径相对 Canvas 前端目录（首项除外），为本地源码检查，不代表运行中的生产版本已验证。

## 方案比较

| 方案 | 裁切方式与优势 | 当前代价/限制 | 选择 |
| --- | --- | --- | --- |
| Mediabunny + WebCodecs | 现有 TypeScript 依赖；支持容器读写、转换、时间裁切、进度和取消；利用浏览器提供的编解码器 | 编解码组合因浏览器/设备而异；下载、输出缓冲占内存；页面关闭不能继续任务 | 本次主方案 |
| ffmpeg.wasm | 浏览器运行 FFmpeg；可复用 FFmpeg 命令与较广格式能力 | 新增 WASM/Worker 分发；官方明确比原生慢，多线程消耗更多 CPU/内存，需额外共享内存环境配置 | 本次不引入 |
| 后端原生 FFmpeg | 编解码配置集中；适合大文件、队列、持久任务与统一客户端行为 | 新增接口/任务管理、鉴权、存储和容量限制；必须验证实际生产媒体运行时和部署版本 | 后续扩展方向 |

Mediabunny 的转换、进度、取消依据[官方转换指南](https://mediabunny.dev/guide/converting-media-files)及 [Conversion API](https://mediabunny.dev/api/Conversion)。ffmpeg.wasm 的资源与性能限制依据[官方 FAQ 源码](https://github.com/ffmpegwasm/ffmpeg.wasm/blob/main/apps/website/docs/faq.md)与[官方基准](https://github.com/ffmpegwasm/ffmpeg.wasm/blob/main/apps/website/docs/performance.md)；该历史基准不可直接用于预测本项目耗时。多线程环境要求见[官方使用示例](https://github.com/ffmpegwasm/ffmpeg.wasm/blob/main/apps/website/docs/getting-started/usage.md)。原生 FFmpeg 精确 seek 语义见[官方文档](https://www.ffmpeg.org/ffmpeg.html)。

## 精度与格式决策

### 任意起止点

FFmpeg `-ss` 配合转码会解码并丢弃 seek 点到目标点之间的内容；`-c copy` 则可能保留该部分。因此“复制码流很快”不能直接满足任意起点精确裁切。[FFmpeg 官方说明](https://www.ffmpeg.org/ffmpeg.html)

Mediabunny 的 `trim.start/end` 单位为秒；`copy: false` 强制转码。[ConversionOptions](https://mediabunny.dev/api/ConversionOptions) 当前安装版 `node_modules/mediabunny/src/conversion.ts` 转码路径会钳制视频 sample 起止时间、平移至新时间轴，并在音频 sample 内按采样点切片。结果时长应通过实际输出再次读取校验；视频画面信息仍受原始帧率限制，音频受采样率和有损编码延迟/填充限制，不承诺无限精度。

注意：网页指南部分段落仍写非默认起点必然触发转码，但 1.65.0 源码已有 `ConversionCopyOptions` 边界策略。实现应以已安装的版本与类型为准，不能照搬旧示例。默认直接转码让本次行为更明确；后续如优化无损拷贝，需同时验证首帧、末帧、B 帧和音画对齐。[Copy options](https://mediabunny.dev/api/ConversionCopyOptions)

### 音频与视频输出

Mediabunny 识别 MP4/M4A、WebM、MP3、WAV 等容器，但容器可读并不保证其编解码器可用。WebCodecs 标准不要求浏览器支持任何特定 codec；必须运行时探测。[格式说明](https://mediabunny.dev/guide/supported-formats-and-codecs)、[WebCodecs 规范](https://w3c.github.io/webcodecs/)

- 视频：优先 MP4/H.264/AAC；无音轨素材应保留无音轨。若降级为 WebM，应使用匹配的 MIME/扩展名，并验证上传及后续节点消费能力。
- 音频：MP3 是输入格式，不等于能够重新编码为 MP3。PCM WAV 使用库内置编码支持，文件较大但无需新增编码器。若要求输出 MP3，需要引入官方 `@mediabunny/mp3-encoder` 扩展。[MP3 编码扩展](https://mediabunny.dev/guide/extensions/mp3-encoder)
- 必须检查目标主轨道是否保留。`conversion.isValid` 为真不意味着全部轨道保留，不能悄悄把带声音视频导成静音视频。[Conversion API](https://mediabunny.dev/api/Conversion)

## 建议实现边界

1. 在音视频节点提供“裁切”，读取实际媒体时长；同时提供范围选择和小数秒输入，并可预览选段。校验有限数、非负起点、终点大于起点且不超过实际时长。
2. 区分读取、处理、上传阶段。等待 `execute()` resolve 才算编码完成，进度到 100% 仍不代表文件最终完成；取消需终止读取、编码或上传，并在离开页面时释放资源。[转换生命周期](https://mediabunny.dev/guide/converting-media-files)
3. 实现复用了已有耐久上传队列：编码后新建上传中节点，本机 IndexedDB 备份文件；服务器确认后标记成功并保存持久地址。断网自动重试，保留源节点。来源区间写入节点 data，沿用 `video_url`/`audio_url` 和 file_id。
4. 错误及取消不产生成功节点、不覆盖原素材；重复提交需互斥。限制输入与输出大小，浏览器端不能把无限时长、大文件都放入 `BufferTarget`。
5. 将格式能力检测、裁切服务、节点状态控制与 Vue 面板分离，便于验证边界与后续换用后台渲染。

## 生产兼容性与验证要求

浏览器计算本身不新增后端接口、数据库迁移或环境变量，可继续消费既有上传和保存接口。此为设计层兼容性判断，**不等于已核验生产基线**。发布前应记录生产版本、上传 MIME/大小限制、读取接口/认证、保存字段兼容及旧客户端回放行为。

至少验证：16 秒视频到 14.5 秒；非关键帧起点（如 1.25–14.5）；带音轨/无音轨视频；MP3 和 WAV 音频；越界输入；不可解码/不可编码格式；取消/失败重试；上传后保存与刷新恢复；原节点未改变。真实浏览器输出需检查容器时长、音轨存在、首末画面与声音，不能仅以 mock 或类型检查替代媒体结果验收。

## 实现后的校正

生产 20261110-canvas-verified 已有 `/api/upload/media-content`；本地模块化后端缺少该读取路由，本次补齐所有权校验后的有界 OSS 流读取，不增加转码 API。输出视频优先 MP4，无可用 H.264/AAC 编码器时尝试 WebM/VP9/Opus；音频 WAV。输入上限 256 MB，输出视频 200 MB、音频 50 MB，与既有上传限制对齐。真实测试结果、AAC 补齐误差、适配补丁及回滚见 [交付与验证记录](../../deploy/releases/20261112-canvas-media-trim/README.md)。
