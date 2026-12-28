# 腾讯 TokenHub 图片模型本地接入

## 当前状态（2026-10-13）

已接入统一图片生成入口 `/hidata_aiend_image/generate` 和 `/hidata_aiend_image/jobs/submit`。两个接口均同步完成；backend 转发超时为630秒，供应商调用超时为600秒。沿用生成 Worker 的下载、OSS 转存和结果持久化链路。

本地8项模拟接口验证通过。两个模型的本地1K文生图真实调用均已成功：3.5首次调用成功，3.0首次返回402后，经用户要求仅重测一次成功，最终结果如下：

| 模型 | 真实调用结果 | 追踪信息 |
| --- | --- | --- |
| Hy-Image-3.0 | 重测成功，已下载有效1024×1024 PNG；20,000 tokens，按参考价格约0.20元 | request_id：49320e33-f568-40f5-bd8c-becd2e31b651 |
| Hy-Image-3.5-preview | 成功生成并下载有效1024×1024 PNG；15,000 tokens，按参考价格约0.15元 | request_id：063f2b1f-ac5a-43cc-b6ea-03cb788f528c |

两张文生图图片保存为`.dev/tencent-image-smoke/hy-image-3-0.png`和`hy-image-3-5-preview.png`，规范化响应保存在同目录JSON中，3.5响应包含编辑历史；实测摘要保存在`live-test-report.json`。已目视确认两张图片均符合“小猫坐在窗台上”的提示词。两次成功生成的参考总费用约0.35元，实际扣费以腾讯账单为准。未测试多轮编辑、2K或4K。

随后按用户要求，各使用本模型已生成小猫图片作为参考图，额外调用一次1K图片编辑，加入中文主标题“窗边的小猫”和副标题“让生活慢下来”。两个模型均生成并下载成功，目视确认两行中文准确、清晰，小猫脸部未被遮挡。3.0用量20,000 tokens，3.5用量15,000 tokens，本轮两张参考总费用约0.35元。

图片及JSON位于`.dev/tencent-image-smoke/text-overlay/`，摘要为`test-report.json`。3.0请求ID为ebeba3a9-38b0-45a3-9920-3c830c21dc1a，3.5请求ID为1a4eabb8-1627-4dd4-a947-d635344e8f0d。

3.5初次下载被本机代理Fake-IP DNS（198.18.*）触发公网IP校验拒绝。已在本地实测脚本中仅对已知腾讯结果COS域名使用系统代理，继续下载同一次生成结果；没有重复生成3.5，生产下载器未更改。3.0首次失败的request_id为003cb0a1-07fc-46e6-a1c6-af08134e8cca，错误码401007；后续重测已成功。

开发数据库配置指向远程共享实例，本次没有修改共享数据库；新增目录项仍默认禁用，真实出图通过后再从管理后台启用。没有部署线上。

## 模型及协议

| 展示名 | 本站模型编码 | 腾讯model值 | 能力与约束 | 供应商参考成本 |
| --- | --- | --- | --- | --- |
| Hy-Image-3.0 | `hy-image-3-0` | `hy-image-v3` | 文生图、最多3张参考图；宽高512–2048且面积不超过1024² | 0.20元/张 |
| Hy-Image-3.5-preview | `hy-image-3-5-preview` | `hy-image-v3.5-preview` | 文生图、参考图、多轮编辑；1K/2K/4K；宽高256–8192且面积不超过4096² | 1K/2K为0.15元/张，4K为0.20元/张 |

两个模型每次生成1张；`size` 的 `1k/2k/4k` 与 `ratio` 会转换为像素尺寸，3.0按官方37个预设尺寸选择最接近比例。3.0不开放2K/4K。省略size和ratio时保留腾讯自动尺寸行为。成本来自用户截图，平台积分继续由现有价格策略计算。

统一协议接受HTTP/HTTPS参考图，3.5本轮最多16张（本站上限），加上编辑历史最多20张。图片需PNG/JPEG；3.0单张≤10MB，3.5单张≤20MB，腾讯负责检查引用图片。平台统一提示词长度、seed范围沿用现有Schema；seed=-1映射为腾讯的0（随机）。输出格式由腾讯决定，统一请求使用默认png；不支持指定quality、negative_prompt、guidance_scale或watermark布尔开关。自定义水印通过`provider_options.footnote`传入（最多16字符）。

3.0支持`provider_options.revise`；3.5支持`session`、`history`、`generate_max_pixels`、`resize_max_pixels`、`use_search_tool`。为避免尺寸冲突，指定size/ratio时不能再传generate_max_pixels。

3.5优先读取`choices[0].delta.image.url`作为最终输出，将本轮请求messages和返回assembled_history一起保存在`provider_metadata.history`，下一轮以`provider_options.history`传回；复用同一session。该上下文接口已实现，未新增专用多轮编辑页面。历史中间图片和最终图片均为12小时临时链接，跨天编辑需要重新提供已转存的参考图。

## 需要补齐的信息

1. TokenHub API Key已填入本地`applications/hidata_aiend/.env`的`TENCENT_TOKENHUB_API_KEY`，3.5鉴权及生图已成功。
2. 两个模型均已真实出图成功，当前文生图测试无需再补齐鉴权或后付费信息。
3. 如使用国际站，提供服务地域和对应接口域名；当前默认中国站`https://tokenhub.tencentmaas.com`。
4. 参考生图实测可提供一张腾讯可读取的PNG/JPEG公网图片链接；需要鉴权或内网链接时，要确认腾讯侧访问方式/白名单。
5. 若需要在页面选择模型，确认目录要写入独立本地数据库还是目前的共享开发数据库，以及启用范围；本次尚未写入共享数据库。

## 本地配置和实测

从仓库根目录运行。

```dotenv
TENCENT_TOKENHUB_ENDPOINT=https://tokenhub.tencentmaas.com
TENCENT_TOKENHUB_API_KEY=填写TokenHub控制台APIKey
TENCENT_TOKENHUB_HY_IMAGE_3_0_MODEL=hy-image-v3
TENCENT_TOKENHUB_HY_IMAGE_3_5_MODEL=hy-image-v3.5-preview
```

配置后重启AIEND；脚本直接加载AIEND `.env`，无需启动整套服务即可实测。

```sh
.dev/venv/bin/python scripts/verify_tencent_images.py
.dev/venv/bin/python scripts/verify_tencent_images.py --live
.dev/venv/bin/python scripts/verify_tencent_images.py --live --model hy-image-3-5-preview --size 2k --ratio 16:9 --reference 'https://你的公网域名/reference.png'
.dev/venv/bin/python scripts/verify_tencent_images.py --live --model hy-image-3-5-preview --history-result .dev/tencent-image-smoke/hy-image-3-5-preview.json --prompt '将背景改为暖色摄影棚'
```

默认只预检查；缺少配置返回退出码2。`--live`才调用付费接口，每个模型一次，默认总供应商参考成本0.35元。脚本不自动重试，结果JSON和下载的图片字节保存在`.dev/tencent-image-smoke/`；`.image`文件后缀表示上游实际编码未做转换。图片下载失败时保留JSON，不重新生图。失败输出含可诊断的错误码和请求ID，不输出密钥。

只注册两个目录项的本地脚本（先预览；明确设置本地DATABASE_HOST/PORT/USER/PASSWORD后才执行）：

```sh
.dev/venv/bin/python scripts/register_tencent_image_models.py --database 本地开发数据库名
.dev/venv/bin/python scripts/register_tencent_image_models.py --database 本地开发数据库名 --execute
```

只允许loopback数据库，默认domains布局，可用`--layout legacy`指定旧布局。保留已有记录的价格、状态和权限。成功实测后在管理后台启用两条模型即可让现有动态模型目录显示；页面模型列表尚未完成实测。

必要验证命令：

```sh
.dev/venv/bin/pytest -q tests/tencent_tokenhub/test_tencent_images.py
```

参考：[腾讯Hy生图调用指南](https://cloud.tencent.com/document/product/1823/135745)、[用户提供的价格文档](https://cloud.tencent.com/document/product/1823/130055)。

## 2026-10-13 线上发布补充

已部署到 Canvas 并启用两个模型，图片统一按成本 2.5 倍销售。hms_cjk 的线上任务均到达腾讯接口，但返回 402 / 403004（账号欠费、服务隔离），两笔费用均已自动全额退回。用户确认后续充值，要求先继续发布及测试其他模型。两个腾讯模型目前尚未完成线上成功出图验收；详见[合并发布记录](../qa/2026-10-13-canvas-tencent-release.md)。
