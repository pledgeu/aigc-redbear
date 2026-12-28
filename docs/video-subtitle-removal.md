# 视频去字幕方案与当前实现

调研日期：2026-09-08；画布自动处理更新：2026-09-09。

## 选型

| 输入情况 | 合适的处理方式 | 局限 |
| --- | --- | --- |
| 可关闭的独立字幕轨（软字幕） | FFmpeg 移除字幕轨，视频/音频流直接复制 | 不能处理已嵌进画面的文字；软字幕与硬字幕可能同时存在 |
| 固定区域的画面字幕（硬字幕） | 字幕蒙版 + 专用视频修复模型 | 修复是重建被遮挡的背景，效果需要样片验证 |
| 背景单一、可以接受画质损失 | 裁剪、模糊、FFmpeg delogo 或 OpenCV 局部填充 | 复杂背景容易糊、拖影或破坏构图 |
| 移动字幕、多位置字幕或剧烈运动 | 分段、逐帧文字检测/跟踪 + 时序修复 | OCR、蒙版精度、跨帧一致性和算力要求更高 |

不建议把“不要字幕”提示词当作对原视频的可靠清理操作。通用视频生成可能改变人物、商品、镜头或时长。

当前选择 WaveSpeed Video Eraser，是因为仓库已有 WaveSpeed 客户端及异步任务持久化架构，新增接口可以复用。官方提供 `video`、`mask_image`、`prompt` 参数，并提示静态遮挡更合适，运动剧烈时效果可能下降。已使用用户提供的15秒样片完成一次真实推理，质量结论见文末。[官方 API 文档](https://wavespeed.ai/docs/docs-api/wavespeed-ai/video-eraser)

自部署可评估 STTN / LaMa / ProPainter。ProPainter 使用跨帧传播与 Transformer 修复，并提供分段和半精度等显存控制选项；其代码与模型官方声明仅限非商业使用，不能直接作为本项目商业部署的默认依赖。[ProPainter 官方仓库](https://github.com/sczhou/ProPainter)；[字幕去除项目](https://github.com/YaoFANGUK/video-subtitle-remover)

## 已实现：软字幕流移除

`applications/hidata_aiend/src/service/video_subtitle_service.py` 提供本地文件函数与命令行。需要 `ffmpeg` 和 `ffprobe` 在 PATH 上。

```bash
.dev/venv/bin/python -m applications.hidata_aiend.src.service.video_subtitle_service \
  /absolute/path/input.mkv /absolute/path/clean.mkv
```

先检测视频流及字幕流，再移除所有字幕流。使用 `-map 0 -map -0:s -c copy`，保留所有其余流、元数据和章节；选择与输入兼容的输出容器，通常保持原扩展名。输出先写到目标目录中的临时文件，再以不覆盖的方式发布。没有字幕轨时返回明确错误，不会声称硬字幕已被清除。[FFmpeg 流复制说明](https://ffmpeg.org/ffmpeg.html#Streamcopy)

该路径目前是本地工具函数/CLI，未加入网页上传接口。

## 已实现：硬字幕异步视频修复处理器

AIEND 模型编码为 `video-subtitle-erase`，在 `model.yaml` 中注册，默认映射 `wavespeed-ai/video-eraser`。复用现有 `WAVESPEED_API_KEY` / `WAVESPEED_ENDPOINT`；可通过 `WAVESPEED_VIDEO_SUBTITLE_ERASE_MODEL` 覆盖兼容接口的模型 ID。

AIEND 内部接口：`POST /hidata_aiend_video/jobs/submit`

```json
{
  "model": "video-subtitle-erase",
  "prompt": "Remove only the subtitle text inside the mask. Reconstruct the background consistently across frames and preserve the surrounding scene.",
  "videos": ["https://your-storage.example/input.mp4"],
  "provider_options": {
    "mask_image": "https://your-storage.example/subtitle-mask.png",
    "mask_padding": 2,
    "source_width": 720,
    "source_height": 1280
  }
}
```

仅接受一个原视频。蒙版支持公网 HTTPS 图片地址，或 `data:image/png;base64,...` 内联 PNG（后者避免临时下载链接与本机代理 DNS 的问题）。白色表示擦除、黑色表示保留，尺寸应与原视频一致。

收费提交前，先读取并解码蒙版，拒绝空白、全白、透明、明显彩色、动图、损坏、超过8MiB或超大尺寸的图片；对黑白图二值化，并默认向外扩展2像素覆盖描边，`mask_padding` 可设0到8。扩展后擦除面积不得超过35%，这是本项目的防误擦策略，并非供应商限制。输入宽高须同时提供，提供后严格检查，不会拉伸蒙版；宽高来自调用方元数据，此阶段不会下载原视频验证其真实性。最后重新上传已检查的PNG供模型使用，并记录蒙版哈希、坐标和面积。

HTTPS下载限制重定向、耗时和大小，检查并固定公网DNS地址，保留TLS主机名校验。使用198.18网段模拟DNS的本机代理会被地址检查拒绝；可以传内联PNG，不应放宽内网访问限制。

不传 `duration`、`resolution`、`ratio`、`fps`、`generate_audio` 等生成参数。服务会拒绝这类不受支持参数，防止把字幕修复误用为重新生成。手动蒙版兼容路径返回供应商原始视频，标记 `requires_media_finalization=true`、`visual_quality_verified=false`；调用方仍需执行合成。网页使用下述自动路径，已经串接输出合成与完整性校验。当前没有动态蒙版或分镜分段能力。

提交立即返回标准 `ProviderJobResponse`，其中包含 `provider_task_id`。调用方必须保存该 ID。查询接口：`POST /hidata_aiend_video/jobs/status`

```json
{
  "model": "video-subtitle-erase",
  "provider_task_id": "prediction-id-from-submit",
  "provider_state": {}
}
```

等待状态返回建议 5 秒的查询间隔；查询仅使用原任务 ID。成功结果采用已有 `VideoGenerateResponse.videos` 格式，可以继续接入平台视频文件持久化流程。

- 提交超时或返回无效任务 ID：424，停止自动重复提交，需核查供应商是否已创建任务。
- 暂时查询失败、未知状态或任务 ID 不匹配：503，不能当作整个任务失败，重试查询同一任务。
- `failed`、`cancelled`、`timeout`、`deleted`：返回现有任务执行器认可的终态证据，停止轮询。
- 已完成但无有效视频：返回终态错误，避免无期限轮询。
- 同步 `/generate`：在发起收费请求前拒绝，要求使用异步接口。

通用画布入口已接入现有 `video_to_video` 队列任务。模型目录同步脚本已包含视频去字幕，沿用后端容器启动时的目录同步；这次代码修改没有直接写生产数据库。

## 画布按钮与自动处理

选中已上传或生成完成的视频节点后，顶部显示与图片节点同款的胶囊工具栏。点击“去字幕”，在旁边创建一个空视频节点及原视频到新节点的连线，进入处理状态。完成后把最终视频写入该节点；不覆盖原视频，也不重新排列其他节点。相同原节点已有运行中的去字幕任务时，重复点击只定位到该任务节点。新节点使用专用模型，隐藏不适用的通用生成参数面板。

前后端沿用已有画布任务、幂等键、积分冻结、输出文件入库与切换项目恢复流程。原有画布保存竞争修复继续保护节点ID、位置、连线和视口，不执行自动排版。

AIEND 自动模式请求使用 `"provider_options":{"auto_detect":true}`，不能同时指定手动蒙版参数：

1. 安全下载原视频（公网HTTPS、DNS固定、最多256MiB），验证单视频轨、60秒以内、最多3600帧、像素总量不超过1920×1080、偶数宽高、8位SDR、从零开始的恒定帧率。AIEND容器已加入FFmpeg。
2. 全片按2fps抽样，本地RapidOCR在受90秒超时约束的独立CPU进程中定位文字。模型权重随依赖安装，不在请求时临时下载；不使用文档展平，保证坐标仍对应原视频。
3. WaveSpeed `any-llm/vision` 的 `google/gemini-2.5-flash` 只选择哪些OCR文字属于对话/旁白字幕，排除招牌、Logo、UI等。每批最多10帧、并发最多4批；模型只能选择已有文字ID，不能提供或改写坐标。选择缺帧、编号无效或明确不确定时停止处理。[视觉接口文档](https://wavespeed.ai/docs/docs-api/wavespeed-ai/any-llm-vision)
4. 将被选文字区域合并为静态蒙版，外扩8像素覆盖描边，继续执行35%面积上限和原视频尺寸校验。没有可靠字幕时返回错误，不猜测底部区域、不提交擦除推理。
5. 上传原视频和检查过的蒙版；只提交一次Video Eraser。持久化供应商任务ID、精确蒙版及原视频SHA-256和上传地址，支持重启恢复，不依赖临时目录继续存在。
6. 模型完成后，校验原片哈希、模型尺寸/帧数/帧率，执行蒙版区域合成、向内4像素边缘融合、全部原音轨复制及逐包验证。仅上传通过检查的最终视频，返回 `requires_media_finalization=false`；下载/上传暂时失败可重试原任务的结果处理，不能重新提交擦除推理。

自动识别是抽样并使用静态区域：短于抽样间隔的字幕、特殊字体、移动文字和复杂遮挡仍可能漏检。未证明某段无字幕时，不根据静音或抽样结果推断精确起止帧；自动模式合成整段的同一蒙版。完整性检查不是“无残字/无闪烁”的视觉认证，保留 `visual_quality_verified=false`。

部署需重新构建AIEND镜像以安装FFmpeg和RapidOCR，并发布后端目录/前端代码。只依赖现有WaveSpeed账号；实测豆包视觉账号欠费，自动流程已不依赖豆包。使用198.18假DNS的开发代理应为下载域名配置真实DNS，不应放宽公网下载检查。

## 用户积分价格：40积分/原视频秒

2026-09-08业务确认：`video-subtitle-erase` 按原视频实际时长收取 **40积分/秒**。沿用平台现有小数秒规则，只对最终积分向上取整，不增加供应商的整秒进位或3秒最低消费。15秒为600积分，15.069秒为603积分，60秒为2400积分。输出视频不重复计费，原视频分辨率不影响单价。

`runtime_model_pricing.py` 中配置了该模型的统一价格；公开模型目录响应和任务创建都会调用同一个解析器，覆盖该模型的旧价格而不改动其他模型。当前数据库全局策略已只读核实为0.01元/积分、50%目标毛利，因此配置中的等效人民币成本为0.20元/秒；它是用户售价的反向折算，不是WaveSpeed真实账单成本。调整全局积分换算策略时，需要同步核对该业务价格。

计费使用上传文件快照中的输入视频时长；缺少有效时长则拒绝报价，不能用生成参数中的时长代替。报价会冻结单价和策略，供应商不返回输入时长时以冻结报价结算，不追溯修改历史任务。前端估价同样支持不按分辨率区分的价格，模型目录缓存版本随本次修改更新。

2026-09-08只读检查时数据库尚无该目录记录；2026-09-09已补齐目录同步配置，部署后由现有启动同步创建。没有在开发验收过程中修改生产目录或用户余额。

## 验证

从实际仓库根目录执行：

```bash
.dev/venv/bin/pytest -q \
  applications/hidata_aiend/tests/test_ws_video_subtitle.py \
  applications/hidata_aiend/tests/test_video_subtitle_tracks.py \
  applications/hidata_aiend/tests/test_subtitle_mask.py \
  applications/hidata_aiend/tests/test_subtitle_output.py
```

供应商测试使用模拟客户端，覆盖输入校验、一次提交、同 ID 查询、所有终态和无效结果。媒体测试用 FFmpeg 创建含视频、两路音频和字幕的真实样片，验证去除后视频/两路音频压缩包 SHA-256、时间戳及包时长保持一致，另检查无字幕、已有输出和处理中断场景。缺少 FFmpeg 时媒体测试会跳过。

## 已实现：模型结果合成与完整性校验

`applications/hidata_aiend/src/service/subtitle_output_service.py` 提供本地函数 `finalize_subtitle_repair` 和CLI：

```bash
.dev/venv/bin/python -m applications.hidata_aiend.src.service.subtitle_output_service \
  /absolute/source.mp4 /absolute/provider-result.mp4 /absolute/mask.png /absolute/clean.mp4 \
  --ranges /absolute/caption-ranges.json --feather 6
```

`--ranges` 是核对过的原片字幕帧区间，如 `[[12,250],[332,366],[380,446]]`，从零计数、结束帧不包含。不传则处理全部帧；传空数组则完全保留原画面。无字幕区间使用原片，不能通过“没有声音”推断没有字幕。`--feather` 默认0，可设0到8，在蒙版内部柔化合成边缘；启用时必须保证字幕与蒙版边界之间有对应的空白边距，避免混回字幕。

- 完整解码检查原片和模型结果的尺寸、帧率、帧数及时间轴。当前只接受从零开始的恒定帧率、8位SDR、无旋转元数据的视频；不隐式拉伸、补帧或降低HDR位深。
- 在RGB三个通道上只使用蒙版范围内的模型像素；其余区域来自原片。最后H.264 CRF16编码会产生正常压缩差异，不承诺区域外像素逐位无损。
- 画面编码完成后单独复制全部原音频轨，避免 `-frames:v` 提前截断最后的音频包。不使用 `-shortest`。
- 发布前重新检查视频帧数/尺寸/帧率，并逐包校验全部音频的SHA-256、时间戳及包时长；失败不发布，已有文件不会覆盖，临时文件自动清理。
- 媒体完整性校验不能判断背景是否真实、是否还有字幕或闪烁；返回 `visual_review_required=true`。

## 真实样片验收（2026-09-08）

用户样片：`红米肠_字幕版.mp4`。720×1280、30fps、452帧，画面时长15.066667秒，音频约15.069秒。没有独立字幕流，属于硬字幕。

WaveSpeed `wavespeed-ai/video-eraser` 已成功处理整段；模型输出保持了尺寸、帧率和帧数。逐秒接触表中字幕已去除，但模型改变了部分未蒙版区域的动作/画面，不能直接交付原始模型输出。已用原片进行区域保护合成，并人工核对字幕起止帧，跳过无字幕的快速动作段。原音频650个包全部保留，SHA-256及时间戳校验通过。

这次样片首次推理使用人工制作的黑白PNG，后续新增的在线预处理由独立回归测试覆盖；不能把首次推理算作新预处理接口端到端验收。产物在 `output/subtitle-qa/`：原始模型结果、区域保护版本、边缘融合验收版、接触表和验证报告。

现有模型在字幕遮挡角色身体、碗沿等有明显结构的区域仍有局部重建失真/接缝。边缘融合能减轻边界，不能修复模型重建错误；不应将当前结果宣传成所有场景无痕去字幕。下一阶段的效果改进应比较短片段修复、逐段更紧的蒙版或动态蒙版模型，而不是只调整提示词。

另核查到WaveSpeed提供 `bria/video-eraser/mask`，接收对齐的蒙版视频，官方当前注明单次最多5秒；其输入协议与当前静态蒙版处理器不同，不能只修改模型环境变量直接替换。[Bria官方接口文档](https://wavespeed.ai/docs/docs-api/bria/bria-video-eraser-mask)

Bria对比实测使用同一原片前2秒、60帧以及对齐的黑白蒙版视频。返回结果为57帧、1.9秒，被新增合成校验拒绝，没有静默补帧或替换默认模型。这是该次调用的观察，不代表所有Bria调用都必然丢帧。

当前蒙版预处理已另用实际样片PNG完成内联解码、二值化、扩展、尺寸检查及真实WaveSpeed上传验证；没有重复提交整段收费任务。

本轮验证：去字幕、蒙版、输出合成、软字幕和WaveSpeed客户端86项测试通过；模型注册及供应商终态14项测试通过，共100项。`git diff --check`通过。更广测试初次因本机SDK缺失无法收集，安装仓库指定版本及 `lab/sdk/maas_seedance_sdk-1.0.0-py3-none-any.whl` 后复跑通过。

## 自动流程实测（2026-09-09）

同一用户样片经本地OCR及WaveSpeed字幕分类，30个抽样帧识别22条字幕；自动蒙版720×1280，外接矩形 `[133,1031,555,1121]`，实际白色覆盖率3.7588%。视觉模型直接回归坐标及Paddle文档展平的试验均发现偏移，因此未用于正式定位，正式路径采用本地OCR原坐标。

使用该自动蒙版另行提交真实Video Eraser任务 `4f4a3d9e90b64ff193c501fe4bcd7205`，完成后走自动结果处理器，输出仍为452帧/30fps/720×1280，原音轨逐包及时间轴检查通过。开发机假DNS不能通过生产下载检查，实测的合成阶段用受限本地适配器提供同一原文件及已下载的模型结果；生产安全下载本身由公网固定DNS/重定向/大小限制测试覆盖，不能把这次实测宣称为已部署网站的完整线上验收。

**画面质量未通过完整验收**：抽样对比中字幕已去除，但前段人物运动处出现明显重建接缝/不匹配背景；视频完整性通过不等于无痕修复。产物 `output/subtitle-qa/auto-ocr/红米肠_自动去字幕.mp4`、`comparison.jpg`、`completed.json` 保留供进一步模型评估，未加入Git。原片始终保留。

浏览器模拟任务验收覆盖按钮、新建空视频节点、原节点到新节点的连线、相同来源重复点击只提交一次、任务完成在新节点显示、刷新后两个节点及连线恢复；无浏览器脚本错误。真实推理与浏览器模拟接口验收分开记录。
