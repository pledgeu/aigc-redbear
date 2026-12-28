# Lovart Docs 结构化调研与 本站 改写底稿

> 整理日期：2026-08-18
> 入口页面：[How Lovart Works](https://www.lovart.ai/zh/docs/getting-started/how-lovart-works)
> 覆盖范围：Lovart Docs 当前侧边栏中的 5 个一级模块、18 个正文页面。
> 使用说明：本文保留原站的信息架构、功能事实和来源链接，正文采用中文结构化转述，作为后续编写 本站 Docs 的调研底稿；不是 Lovart 原文镜像。页面截图、演示图片及站外用户指南未复制。

## 目录

1. [Getting Started](#1-getting-started)
2. [How to Prompt](#2-how-to-prompt)
3. [Edit Your Design](#3-edit-your-design)
4. [Export Your Assets](#4-export-your-assets)
5. [Reference](#5-reference)
6. [改写为 本站 Docs 前的核对清单](#6-改写为-本站-docs-前的核对清单)
7. [页面覆盖清单](#7-页面覆盖清单)

---

## 1. Getting Started

### 1.1 How Lovart Works

来源：[How Lovart Works](https://www.lovart.ai/zh/docs/getting-started/how-lovart-works)

#### 产品定位

Lovart 将自己定义为 AI 设计 Agent。用户提供目标描述、参考文件或品牌资料后，系统负责选择模型、生成素材、用 AI 编辑素材，并在统一画布上交付可继续修改和导出的结果。其核心卖点不是单个设计工具，而是从需求到成品的端到端工作流。

#### 基本工作流

1. 用户用自然语言说明需求，也可以附加参考文件和 Brand Kit。
2. Agent 根据任务在多种图片、视频等模型之间进行路由和选择。
3. 生成结果进入无限画布，用户可以选择任意元素继续编辑。
4. 完成后按目标平台或下游工具所需格式导出。

#### 核心组成

- 统一创作空间：图片、广告、幻灯片和视频等内容集中在一个无限画布中生成、编辑和组织。
- AI Skills：把提示词、模型选择、专业设计规则和多步操作封装成一键工作流。
- 自然语言与可视化编辑：支持对选中元素描述修改，也支持裁剪、抠图、扩图、分层等工具。
- 自动模型路由：系统按任务选择适合的图片或视频模型，用户也可以指定模型。
- 成品导出：覆盖 PNG、JPEG、SVG、PSD、PPTX、PDF、HTML、MP4 等场景相关格式。

#### Skills 分类

- Branding：Logo、品牌系统和活动视觉。
- Marketing：适配平台和营销目标的广告及活动素材。
- Social Media：社交平台帖子、封面和缩略图。
- Video：从 brief 生成分镜、角色一致的视频内容和转场。

#### 使用提示

- 不确定功能或工具时，可以直接向 Agent 询问。
- 编辑后的版本作为新素材放到画布中，原始素材仍然保留，便于回退和对比。
- 对常见任务优先从 Skill 开始；对自由探索或特殊任务使用普通提示词。

### 1.2 Things You Should Set Up First

来源：[Things You Should Set Up First](https://www.lovart.ai/zh/docs/getting-started/things-you-should-set-up-first)

#### 首次使用前配置 Brand Kit

Brand Kit 用于全局保存品牌 Logo、颜色、字体、摄影风格和设计规范。一个账号可以为不同品牌或客户建立独立套件，生成时选择相应套件，避免不同品牌资产混用。

基本操作：

1. 从首页左侧工具栏进入 Brand Kit 管理器。
2. 手动上传 Logo、字体、色板和设计说明，或上传品牌手册 PDF 让系统自动解析。
3. 在项目顶部选择 Brand Kit，使其作用于项目内后续生成。
4. 也可以在单次提示中使用 `@` 指定 Brand Kit，仅影响当前请求。

### 1.3 Design Your First Project

来源：[Design Your First Project](https://www.lovart.ai/zh/docs/getting-started/design-your-first-project)

#### 使用 Quickstart Project

首页输入框下方按 Design、Branding、Video 等类别展示预设项目。选择预设后，系统载入提示词、模型和参考文件；点击生成会创建项目并把成品放到画布中。运行预设需要足够积分，失败时可补充积分或更换模型。

#### 生成第一张图片

1. 从首页创建空白项目。
2. 在输入框中用自然语言描述主体、场景、风格、光线、构图或镜头等要求。
3. 发送提示，让 Agent 解析意图并执行生成。
4. 在画布中检查结果，继续对话或使用画布工具迭代。

#### 编辑第一张图片

- 选中画布图片后，可在输入框中描述想要的修改；修改结果作为新图片返回。
- 顶部工具栏提供 Upscale 等一键操作。
- 使用 Mark 工具、`M` 或 `Cmd/Ctrl + 单击` 标记局部区域，再描述精确修改。
- Multi-Angles 可调整主体或虚拟相机角度，生成同一对象的新视角。

#### 图片转视频

选中图片，将它加入当前输入上下文，然后描述视频时长、动作或效果。Agent 根据静态图生成带动态效果的视频；完成后应检查画面和声音。

#### 导出与发布

- 选中一个对象后使用导出按钮下载单个素材。
- 框选多个对象可批量导出；多对象支持 PSD。
- 画布中的发布入口用于把作品发布到 Lovart 社区。

---

## 2. How to Prompt

### 2.1 Adding References

来源：[Adding References](https://www.lovart.ai/zh/docs/how-to-prompt/adding-references)

#### Upload Files

上传文件用于把图片、视频或 PDF 加入 Agent 的对话上下文。它与 Add to Canvas 的区别是：前者用于给 Agent 提供参考，后者把素材直接放到画布供选择和编辑。

使用方式：

- 点击输入框左下角的 `+`，选择 Upload Files。
- 或把文件直接拖放到输入框。

支持格式与限制：

- 图片：JPG、PNG。
- 视频：MP4、MOV。
- 文档：PDF。
- 单次对话输入最多包含 10 个上传项。
- 高分辨率源文件通常有利于获得更好的生成结果。

#### Assets Library

素材库跨项目保存可复用的角色、音频和视频资源。用户可以选择平台预置素材或上传自己的素材；选中后，资源以 `@` Mention 的形式附加到当前提示中。

适用场景：

- 在多个项目中复用固定角色、配音或视频片段。
- 同时引用 Assets Library 和 Brand Kit，使主体与品牌风格都保持一致。
- 对只使用一次的参考文件，优先使用 Upload Files，不必放入长期素材库。

#### Brand Kit

Brand Kit 保存品牌视觉身份及设计规则，并能跨任务、会话和项目复用。

操作要点：

1. 在首页的 Brand Kit 管理器中创建套件。
2. 手动上传 Logo、字体、色板、摄影素材和规范，或解析已有品牌手册。
3. 随时增删、替换套件内容；修改影响后续生成。
4. 在输入框用 `@` 只作用于一次生成，或在画布左上角选择后作用于整个项目。

原站记录的账号配额：

| 套餐 | Brand Kit 数量 |
| --- | ---: |
| Free | 1 |
| Starter | 5 |
| Basic | 10 |
| Pro | 30 |
| Ultimate / Ultimate Teams | 100 |

> 本站 改写注意：以上配额属于 Lovart 的动态商业信息，不能直接沿用，需替换为 本站 当前套餐规则。

### 2.2 Selecting AI Models

来源：[Selecting AI Models](https://www.lovart.ai/zh/docs/how-to-prompt/selecting-ai-models)

#### Select AI Models

模型面板用于设置当前任务的模型偏好：

- Auto On：由 Agent 根据任务自动选择适合的模型。
- Auto Off：用户选择偏好的图片、视频或 3D 模型。
- 模型选择是偏好而非绝对锁定；Agent 仍可能在相近模型间权衡质量、速度与稳定性。
- 如果必须锁定某一模型，应在提示中使用 `@` Mention；它的优先级高于模型偏好。

#### Image Generator

快捷键：`A`

Image Generator 绕过 Agent 的自动决策，直接使用指定图片模型执行提示。适合已经明确模型、分辨率和宽高比的任务。

操作流程：

1. 从画布工具栏或输入框打开 Image Generator，也可按 `A`。
2. 输入图片描述。
3. 选择模型，并配置该模型支持的分辨率、宽高比等参数。
4. 可选上传参考文件或选择画布上的图片。
5. 点击生成，结果进入画布。

不同模型的参数不同，面板只显示当前模型实际支持的选项。

#### Video Generator

快捷键：`S`

Video Generator 用指定视频模型直接处理提示和输入媒体。设置项可能包括模型、分辨率、宽高比、时长，以及参考图、参考视频、音频、首尾帧等模型支持的输入。

操作流程与 Image Generator 类似：打开工具、填写提示、配置参数和参考素材、执行生成。生成的视频进入画布。

### 2.3 Chat Tools

来源：[Chat Tools](https://www.lovart.ai/zh/docs/how-to-prompt/chat-tools)

#### Mention

输入 `@` 可指定模型、Brand Kit 或画布元素作为当前任务上下文。Mention 是高优先级指令，能够覆盖 Select AI Models 设置的软偏好。

操作要点：

1. 在输入框中键入 `@` 打开可引用对象列表。
2. 继续输入关键词筛选并选择对象。
3. 被选对象附加到当前生成请求。
4. 也可以点击画布元素，把它加入输入框上下文。

单次输入中，文件、图片和 Mention 等上下文元素合计最多 10 个。

#### Web Search

Web Search 把实时网页数据纳入设计上下文，可用于趋势研究、视觉参考、事实数据和设计流程调研。

三种触发方式：

- 从输入框 `+` 菜单开启 Web Search。
- 直接在提示中要求搜索某个主题。
- 在提示中粘贴公开网页链接，让系统分析页面。

适合提取参考网站的构图、色板、字体和布局规律，也可以与上传文件结合。需要登录、认证或付费墙后的网页不受支持。

#### Thinking & Fast Mode

- Thinking Mode：用更多推理时间产生完整、结构化的方案，适合品牌系统、多阶段活动、战略决策和长期内容系列。
- Fast Mode：快速生成多个创意方向，适合早期发散、并排比较、局部微调和搜集视觉参考。
- 通过输入框右下角的灯泡图标切换模式。

#### Voice Mode

Voice Mode 支持通过麦克风和 Agent 交流。进入语音模式后说话，系统实时转写到输入框；用户确认文本后再发送。使用前应确保浏览器或系统已允许麦克风权限。

#### OpenClaw

Lovart 可通过 Skill 接入 OpenClaw 环境，并使用账号的 `access_key` 和 `secret_key` 完成认证。原页面把具体安装步骤放在站外的 OpenClaw User Guide 中。

限制与前提：

- 需要有效的 Lovart 账号和密钥。
- CLI 安装要求具备基本终端操作能力，也提供 ClawHub 安装方式。
- 原页面说明本地处理能力与 GPU、CPU 和内存有关。

> 本站 改写注意：如 本站 没有 OpenClaw 集成，应删除本节或替换为实际开放平台、插件或 API 接入方式。

#### Chat History

Chat History 按项目列出历史会话。用户从画布右上角的 New Chat / History 入口打开列表，然后选择会话回看。它负责对话回溯；Generated Files 则用于集中浏览和下载生成文件。

### 2.4 Agent Skills

来源：[Agent Skills](https://www.lovart.ai/zh/docs/how-to-prompt/agent-skills)

#### Lovart Skills

内置 Skills 是面向具体创作任务的一键工作流。每个 Skill 封装任务所需的提示词经验、设计规则、模型选择和多步流程；Agent 会询问缺失信息并按流程交付结果。

使用流程：

1. 在新项目的空输入框查看 Skills，或点击输入框左下角的 Skills 图标打开 Skill Book。
2. 按 Branding、Marketing、Social Media、Video 等类别选择 Skill。
3. 简述目标并上传参考资料。
4. 回答 Agent 追加的问题，让工作流继续执行。

#### Custom Skills

Custom Skills 把一次成功的项目对话提炼为可重复执行的工作流，适合沉淀品牌或团队自己的流程。

创建与复用：

1. 开启 Thinking Mode，通过一段聚焦的对话完成满意的结果。
2. 在 Skill Book 中选择 Create a Skill，并保存到 My Skills。
3. 在新会话中选择保存的 Skill，对新的输入重复同类流程。
4. 随业务变化修改 Skill 的说明和示例。

限制：Custom Skills 仅在 Thinking Mode 中可用，而且当前会话至少需要完成一次 Agent 对话。为了获得干净的流程，创建 Skill 的源会话应尽量减少无关试错和绕行。

### 2.5 Other Things You Can Prompt to Create

来源：[Other Things You Can Prompt to Create](https://www.lovart.ai/zh/docs/how-to-prompt/other-things-you-can-prompt-to-create)

#### Font Generator

Font Generator 根据参考图片、文字描述或两者组合生成自定义字体。字体会保存到 My Fonts，可用于画布文字层。

使用建议与限制：

- 参考图最好只包含一种清晰字体；多种字体会影响识别。
- 可在参考图基础上加入简短风格描述，以调整宽窄、衬线或圆润程度。
- 生成字体可跨项目复用。
- 原页面仅声明支持拉丁字符。
- 字体不能作为 TTF/OTF 下载，只能在 Lovart 画布内使用。
- Free 账号最多保存 10 个生成字体；更高套餐的额度需查看当前定价。

#### Lovart Slides

Slides 根据 brief、提纲、参考图片或 PDF 生成完整演示文稿。Agent 负责研究和整理内容、安排页面顺序，并维持整套幻灯片的视觉一致性。

流程：

1. 在对话中要求生成演示文稿，并提供文本、结构化要点、图片或 PDF。
2. 每页幻灯片以独立高分辨率图片进入画布，并自动组织在一个 Frame 中。
3. 通过 Quick Edit、Mark / Touch Edit、Edit Elements、Edit Text 修正文案或替换视觉元素。
4. 导出为 PNG、JPEG、PDF、PPTX 或带可编辑文字的 PPTX，再在 PowerPoint、Google Slides 或 Keynote 中继续编辑。

提示与限制：

- 简短提纲比完全模糊的 brief 更容易生成有结构的文稿。
- 可附带参考演示图，帮助锁定布局和色板。
- 生成前应用 Brand Kit，有利于统一颜色、字体和 Logo 位置。
- 原页面明确说明幻灯片首先以图片形式生成；导出后的具体可编辑程度需要在 本站 文档中准确描述。

#### Video Clipper

Video Clipper 把多个视频、图片、音频和文字组装成一个成片，可执行裁剪、拼接、叠加音轨、字幕和标题。

推荐的提示写法：

- 明确每段素材的起止时间、使用顺序和持续时长。
- 指定字幕或标题的文本、出现时间和位置。
- 指定音轨的开始时间与音量。
- 对图片轮播说明单图展示时长和整体配乐。

成片返回画布。越精确的时间描述，通常越容易获得可预测的剪辑结果。

---

## 3. Edit Your Design

### 3.1 Basic Editing

来源：[Basic Editing](https://www.lovart.ai/zh/docs/edit-your-design/basic-editing)

#### Adjust

选中图片后，从顶部工具栏打开 Adjust 面板，用滑块调整光线、曝光、鲜艳度、饱和度、暗角等视觉参数。适合不需要生成式修改的快速手动校色。

#### Crop

Crop 通过拖动裁剪框、输入精确宽高或选择预设宽高比重新取景。网格线可辅助主体对齐；按 `Esc` 取消，裁剪过度可用 `Cmd/Ctrl + Z` 撤销。它与 Expand 相反，后者通过 AI 向外补全画面。

#### Flip

选中图片后在顶部工具栏选择 Flip，再指定水平或垂直方向，实现镜像翻转。必要时可继续旋转或裁剪。

#### Rotate

Rotate 支持按 90 度步进或输入自定义角度旋转图片。旋转后若出现空白边角，可以继续裁剪调整画面。

### 3.2 Basic AI Editing

来源：[Basic AI Editing](https://www.lovart.ai/zh/docs/edit-your-design/basic-ai-editing)

#### Upscale

Upscale 将图片提升到 2K、4K 或 8K，适合打印、大屏和高分辨率交付。原页面建议直接升到最终目标分辨率，不要多次逐级放大；先完成裁剪和扩图，再进行最终放大，可以避免处理无用区域。

#### Remove Background

Remove BG 自动识别主体并把背景替换为透明。主体与背景对比清晰时效果更稳定；复杂边缘或头发可能需要再用 Eraser 或 Edit Elements 细化。如果目标是替换成另一个具体背景，可直接向 Agent 描述修改，而不是只执行透明抠图。

#### Eraser

Eraser 用画笔涂抹不需要的对象、人物或文字，再由 AI 根据周围内容填补空缺。细节区域使用小画笔，大范围区域使用大画笔。若需要保留对象并移动位置，应改用 Move Object。

#### Expand

Expand 向原图边界外扩展，并用 AI 补全场景。用户可以选社交平台预设、设置宽高比或拖动边界。适合把 1:1 等构图转换为 16:9、增加留白或为文字腾出位置。完成扩图后再执行 Upscale。

### 3.3 Advanced AI Editing

来源：[Advanced AI Editing](https://www.lovart.ai/zh/docs/edit-your-design/advanced-ai-editing)

#### Quick Edit

快捷键：`Tab`

选中画布图片后，Quick Edit 提供常见调整预设，也允许输入自定义编辑提示。点击 Swap 查看更多预设，选定调整后运行。它适合在画布上并排生成多个版本进行 A/B 对比。

#### Mark / Touch Edit

快捷键：`M` 或 `Cmd/Ctrl + 单击`

Touch Edit 允许用户标记图片中的具体对象，再用自然语言描述局部修改。系统会识别并标注对象，标记作为上下文进入输入框；也可在标记后按 `Tab` 打开 Quick Edit。单次提示最多支持 10 个标记，适合一次处理多个局部对象。

#### Edit Elements

Edit Elements 使用 AI 把图片拆分为可独立操作的主体、背景和文字等图层。拆分后可以移动、缩放、旋转和重新排版，也可以修改文字层的内容、字体和大小。完成后可将多图层导出为 PSD，或先 Flatten 再导出普通图片。主体、文字和背景边界清晰的图片通常更适合自动分层。

#### Edit Text

Edit Text 修改图片中已经存在的文字，并尽量保留原始字体和视觉风格。适合修改 AI 海报标题、纠正商品标签错字等。若需要移动文字或改变字体样式，应使用 Edit Elements；若要添加新文字，应使用 Text 工具。

### 3.4 AI Transformation

来源：[AI Transformation](https://www.lovart.ai/zh/docs/edit-your-design/ai-transformation)

#### Multi-Angles

Multi-Angles 从单张图片生成同一主体的其他视角，常用于商品多角度图、角色设定和视频分镜。

- Subject Mode：在画面内旋转、倾斜或缩放主体。
- Camera Mode：围绕主体调整虚拟相机的旋转、倾斜或距离。
- 可以拖动控制器，也可以输入 Rotate、Tilt、Scale 参数。
- 每次结果以新图片进入画布，原图保留。

原页面按 8 个旋转档、4 个倾斜档、3 个缩放档计算出 96 种参数组合。实际使用时可先每次只改一个参数，确认影响后再组合。

#### Move Object

Move Object 先用矩形或套索选择图片内的一个对象，再拖到目标位置。系统生成新图，同时按周围场景补齐对象原来的位置。复杂画面中应尽量让选择区域贴合对象；若要同时重排多个对象，Edit Elements 更合适。

#### Vectorize

Vectorize 把 PNG、JPG 等光栅图按轮廓和形状转换为多路径 SVG，适合 Logo、图标和插画。背景先移除通常能获得更干净的路径。

限制：原页面表示 Lovart 画布暂时不能预览或编辑矢量路径，需要导出 SVG 后在 Illustrator、Figma 等工具中继续编辑。完成的品牌 SVG 可以再保存到 Brand Kit。

#### Mockup

Mockup 把平面设计贴到海报、包装、服装等真实物体表面。基本流程是：选择包含真实物体的底图、打开 Mockup、上传设计稿、在检测到的表面上调整位置，最后 Rasterize 固化并导出 PNG/JPEG。

如果没有底图，可以先生成样机场景；固化后可再 Upscale。也可以直接在提示中描述“把此 Logo 放到某个场景的物体上”，由 Agent 一次完成场景生成和贴图。

### 3.5 Canvas Objects

来源：[Canvas Objects](https://www.lovart.ai/zh/docs/edit-your-design/canvas-objects)

#### Add to Canvas

通过画布工具栏的上传按钮，或直接拖放，把图片和视频加入画布。加入后可以选中并使用编辑工具。它与 Upload Files 的区别是：Add to Canvas 面向可视化编辑，Upload Files 面向对话参考。

#### Frame

快捷键：`F`

Frame 是无限画布中的矩形容器，可用于组织多面板布局、相关素材和特定导出尺寸的画板。拖动可定义尺寸，单击可创建默认的 1024×1024 Frame。图片、视频、文字和形状都可以放入 Frame。

#### Shapes

Shapes 提供矩形、椭圆、直线等基础图形，可用作遮罩、背景和图形元素。支持调整尺寸、圆角、描边和填充；配合智能参考线可建立网格、卡片和重复结构。

#### Pencil

快捷键：`P`

Pencil 用于在画布上绘制自由曲线，可设置线宽、透明度和颜色。适合草图和有机形状，也可以与 Shapes 和 Text 结合。

#### Text

快捷键：`T`

Text 在画布上创建独立可编辑文字层，支持字体、字号、字重、对齐和层级设置。它用于新增标题、正文和标签；Edit Text 则用于修改 AI 生成图片内部已有的文字。

### 3.6 Customize Your Canvas

来源：[Customize Your Canvas](https://www.lovart.ai/zh/docs/edit-your-design/customize-your-canvas)

#### Select

快捷键：`V`

Select 用于选择、移动、缩放和管理画布元素。按住 `Shift` 可多选。选中素材后，顶部栏提供 Upscale、Remove BG、Mockup、Eraser、Edit Elements、Edit Text、Expand、Crop 等快捷操作；右键菜单提供复制粘贴、图层顺序、成组、锁定、导出和删除。选中素材后按 `Tab` 可进入 Quick Edit。

#### Hand

快捷键：`H`，或按住 `Spacebar` 临时启用。

Hand 用于平移和缩放视图，不会移动画布中的元素，适合在大型项目中安全浏览。

#### Canvas Background

从画布背景入口选择预设颜色或输入自定义颜色值，用于调整工作区背景。此背景与放在画布上的图片对象是不同概念。

#### Layer

Layer 面板集中列出项目中的对象及其历史。用户可以在复杂画布中定位对象，也可以通过眼睛图标控制单个对象的显示和隐藏。

#### Generated Files

Generated Files 面板列出 Agent 在当前项目生成的全部文件，并为每个文件提供下载入口。它用于找交付物；Chat History 用于回看产生这些交付物的对话。

#### Mini Map

Mini Map 显示整个项目的缩略概览。打开后可在小地图中拖动，快速移动当前画布视野；Hand 则用于直接平移和缩放。

---

## 4. Export Your Assets

### 4.1 Export Formats

来源：[Export Formats](https://www.lovart.ai/zh/docs/export-your-assets/export-formats)

#### 导出方式

- 单素材：选中画布对象后点击导出。
- 多素材：框选多个对象后点击导出；多对象支持 PSD。
- 社区发布：使用画布发布入口把作品发布到 Lovart 社区。

#### 格式矩阵

| 素材类型 | 导出格式 |
| --- | --- |
| 图片 | PNG、JPEG |
| 视频 | MP4 |
| 幻灯片 | PDF、PPTX、带可编辑文字的 PPTX |
| 布局 | HTML |
| 矢量化对象 | SVG |
| 多个对象 | PSD |

> 本站 改写注意：导出能力必须逐项根据当前产品实测，不应直接沿用此表。

---

## 5. Reference

### 5.1 Models & Pricing

来源：[Models & Pricing](https://www.lovart.ai/zh/docs/reference/models-and-pricing)

该页面本身不维护模型与价格明细，只引导用户前往实时更新的 Pricing 页面。本站 可以沿用这种“稳定文档引用动态价格页”的方式，避免在多处重复维护容易过期的数据。

### 5.2 Keyboard Shortcuts

来源：[Keyboard Shortcuts](https://www.lovart.ai/zh/docs/reference/keyboard-shortcuts)

| 快捷键 | 工具或动作 |
| --- | --- |
| `V` | Select |
| `H` | Hand（平移/缩放） |
| 按住 `Spacebar` | 临时启用 Hand |
| `Shift + 单击` | 多选元素 |
| `A` | Image Generator |
| `S` | Video Generator |
| `@` | 打开 Mention 面板 |
| `F` | Frame |
| `T` | Text |
| `P` | Pencil |
| `M` 或 `Cmd/Ctrl + 单击` | Mark / Touch Edit |
| `Tab` | 对选中元素执行 Quick Edit |
| `Cmd/Ctrl + Z` | 撤销 |
| `Esc` | 退出当前模式或取消 |

> 本站 改写注意：快捷键必须在 Windows、macOS 及主要浏览器中分别验证，尤其要检查是否与浏览器默认行为冲突。

### 5.3 How to Enable Hardware Acceleration in Your Browser

来源：[How to Enable Hardware Acceleration in Your Browser](https://www.lovart.ai/zh/docs/reference/how-to-enable-hardware-acceleration-in-your-browser)

#### 问题背景

Lovart 画布依赖 WebGL。浏览器关闭硬件/图形加速时，WebGL 可能不可用，进而导致画布图片无法显示。修改设置后需要刷新页面或重启浏览器。企业管理设备的相关选项可能被 IT 策略锁定。

#### Chrome

1. 打开设置，进入 System，或访问 `chrome://settings/system`。
2. 开启“Use hardware acceleration when available”或新版中的“Use graphics acceleration when available”。
3. 点击 Relaunch 重启浏览器。

#### Edge

1. 打开设置中的 System and performance，或访问 `edge://settings/system`。
2. 开启“Use graphics acceleration when available”。
3. 点击 Restart。

#### Firefox

1. 打开 Settings，在 General 页找到 Performance。
2. 保持“Use recommended performance settings”开启，或取消该选项后手动开启硬件加速。
3. 重启浏览器。

#### Safari

Safari 不提供对应的手动开关，由 macOS 自动管理。如果画布仍无法显示，原站建议改用 Chrome。

#### 仍未解决时

- 确认浏览器已经重启或页面已经刷新。
- 更新操作系统和显卡驱动。
- 在 Chrome/Edge 打开 `chrome://gpu` 或 `edge://gpu`，检查 WebGL 是否显示为 Hardware accelerated。
- 若仍失败，联系产品支持团队。

---

## 6. 改写为 本站 Docs 前的核对清单

### 6.1 全局替换不能只做名称替换

需要先把每一项功能映射到 本站 的真实实现，再决定保留、重写或删除：

| Lovart 概念 | 本站 改写前需要确认 |
| --- | --- |
| Agent | 本站 中的正式名称、入口、任务边界和失败处理 |
| Infinite Canvas | 本站 是否存在画布、画布能力及对象模型 |
| Brand Kit | 品牌资产包含哪些字段、作用域、套餐配额 |
| Assets Library | 支持的素材类型、跨项目复用和权限规则 |
| Skills / Custom Skills | 是否有内置工作流、创建方式、共享和版本管理 |
| Thinking / Fast | 是否存在模式切换，以及真实行为差异 |
| Model selection | 自动路由、手动偏好、强制锁定的优先级规则 |
| Image / Video Generator | 可用模型、参数、参考输入和计费方式 |
| AI editing | 抠图、扩图、擦除、局部编辑、分层等真实支持范围 |
| Slides / Video Clipper / Font | 是否已有对应产品能力及已知限制 |
| OpenClaw | 替换为 本站 的真实插件、API 或集成能力 |
| Export | 每种资产真正可导出的格式与可编辑程度 |
| Community | 是否存在发布、公开展示、审核和隐私机制 |

### 6.2 所有动态信息单独核验

- 当前模型列表、模型版本和上下线状态。
- 积分消耗、订阅套餐和配额。
- 上传大小、文件数量、时长、分辨率等限制。
- 浏览器、系统和硬件兼容性。
- 快捷键及其跨平台差异。
- 导出格式和批量导出能力。
- 第三方集成、认证方式和密钥安全要求。

### 6.3 建议的 本站 文档写作模板

每个功能页面可以统一使用以下结构：

1. **功能简介**：一句话说明解决什么问题。
2. **适用场景**：帮助用户判断何时使用。
3. **使用前准备**：权限、套餐、素材和环境要求。
4. **操作步骤**：按界面实际顺序描述，并配 本站 截图。
5. **参数说明**：解释每个选项及默认值。
6. **结果与后续操作**：结果出现在哪里、怎样继续编辑或导出。
7. **限制与计费**：明确数量、大小、格式、积分和套餐限制。
8. **故障排查**：列出典型错误、原因和解决办法。
9. **相关功能**：形成可导航的文档网络。

---

## 7. 页面覆盖清单

共 18 个正文页面，以下链接均已纳入本文：

| # | 模块 | 页面 | 状态 |
| ---: | --- | --- | --- |
| 1 | Getting Started | [How Lovart Works](https://www.lovart.ai/zh/docs/getting-started/how-lovart-works) | 已整理 |
| 2 | Getting Started | [Things You Should Set Up First](https://www.lovart.ai/zh/docs/getting-started/things-you-should-set-up-first) | 已整理 |
| 3 | Getting Started | [Design Your First Project](https://www.lovart.ai/zh/docs/getting-started/design-your-first-project) | 已整理 |
| 4 | How to Prompt | [Adding References](https://www.lovart.ai/zh/docs/how-to-prompt/adding-references) | 已整理 |
| 5 | How to Prompt | [Selecting AI Models](https://www.lovart.ai/zh/docs/how-to-prompt/selecting-ai-models) | 已整理 |
| 6 | How to Prompt | [Chat Tools](https://www.lovart.ai/zh/docs/how-to-prompt/chat-tools) | 已整理 |
| 7 | How to Prompt | [Agent Skills](https://www.lovart.ai/zh/docs/how-to-prompt/agent-skills) | 已整理 |
| 8 | How to Prompt | [Other Things You Can Prompt to Create](https://www.lovart.ai/zh/docs/how-to-prompt/other-things-you-can-prompt-to-create) | 已整理 |
| 9 | Edit Your Design | [Basic Editing](https://www.lovart.ai/zh/docs/edit-your-design/basic-editing) | 已整理 |
| 10 | Edit Your Design | [Basic AI Editing](https://www.lovart.ai/zh/docs/edit-your-design/basic-ai-editing) | 已整理 |
| 11 | Edit Your Design | [Advanced AI Editing](https://www.lovart.ai/zh/docs/edit-your-design/advanced-ai-editing) | 已整理 |
| 12 | Edit Your Design | [AI Transformation](https://www.lovart.ai/zh/docs/edit-your-design/ai-transformation) | 已整理 |
| 13 | Edit Your Design | [Canvas Objects](https://www.lovart.ai/zh/docs/edit-your-design/canvas-objects) | 已整理 |
| 14 | Edit Your Design | [Customize Your Canvas](https://www.lovart.ai/zh/docs/edit-your-design/customize-your-canvas) | 已整理 |
| 15 | Export Your Assets | [Export Formats](https://www.lovart.ai/zh/docs/export-your-assets/export-formats) | 已整理 |
| 16 | Reference | [Models & Pricing](https://www.lovart.ai/zh/docs/reference/models-and-pricing) | 已整理 |
| 17 | Reference | [Keyboard Shortcuts](https://www.lovart.ai/zh/docs/reference/keyboard-shortcuts) | 已整理 |
| 18 | Reference | [How to Enable Hardware Acceleration in Your Browser](https://www.lovart.ai/zh/docs/reference/how-to-enable-hardware-acceleration-in-your-browser) | 已整理 |
