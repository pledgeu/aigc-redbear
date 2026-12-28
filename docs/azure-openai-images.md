# Azure OpenAI 图片模型接入

本次提供可切换的 Azure 图片通道，覆盖现有 Image2 / Image2.5 文生图和参考图编辑。代码默认使用 WaveSpeed；仅填写密钥不会切换流量。后续用户已配置 Azure 路由并授权真实出图验证，结果见文末。本次没有修改数据库服务商、价格或 Azure 资源。

## 已核对的部署（2026-09-29）

Chrome 中的 Microsoft Foundry 显示资源 `hidata` 位于 `swedencentral`，以下部署状态均为成功：

| 产品入口 | Azure 部署名 | 模型版本 |
| --- | --- | --- |
| Image2 | `gpt-image-2` | `2026-04-21` |
| Image2.5（默认） | `gpt-image-2.5-flare` | `2026-09-08` |
| Image2.5（可选） | `gpt-image-2.5-sunburst` | `2026-09-08` |

Image2 部署详情显示每分钟请求数为 2；正式切换前按实际吞吐需求检查配额。

## API Key 填写模板

将下面配置合并到 `applications/hidata_aiend/.env`，不要覆盖文件中其他服务商配置。Docker Compose 同样读取这个文件；不要填写 `deploy/env/hidata_aiend.env`。API Key 从 Azure 的“密钥和终结点”或部署页复制 KEY 1 / KEY 2，填在服务端，不放进前端环境变量或提交到 Git。

```dotenv
# 填好后启用 Azure；只切一个模型时，另一个仍填写 wavespeed
GPT_IMAGE_2_PROVIDER=azure_openai
GPT_IMAGE_2_5_PROVIDER=azure_openai
AZURE_OPENAI_ENDPOINT=https://hidata.cognitiveservices.azure.com
AZURE_OPENAI_API_KEY=替换为你的Azure资源APIKey
AZURE_OPENAI_API_VERSION=2025-04-01-preview
AZURE_OPENAI_IMAGE_2_DEPLOYMENT=gpt-image-2
AZURE_OPENAI_IMAGE_2_5_DEPLOYMENT=gpt-image-2.5-flare
```

Image2.5 改用 Sunburst 时，将最后一项改成 `gpt-image-2.5-sunburst`。这里填写的是**部署名称**。终结点只填 HTTPS 资源根地址，不要附加 `/openai/deployments/...` 或 `api-version`。

门户的自动示例显示 `2024-02-01`；此适配器按 [Microsoft 图片 API 文档](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/dall-e) 使用 `2025-04-01-preview`，并保留版本配置项。该版本已通过当前 Image2 部署的真实文生图和编辑验证。

本机代理使用 Fake-IP DNS 时，默认的公网地址检查会拦截参考图。只对自有存储填写精确域名，例如：

```dotenv
AZURE_OPENAI_REFERENCE_HOSTS=hidataai-hms.oss-cn-guangzhou.aliyuncs.com
```

此配置允许使用代理下载上述指定域名的图片，仍要求 HTTPS、有效证书、443 端口、无用户名密码，禁止跟随重定向，并限制下载时长与大小。其他域名继续进行公网 IP 校验和 DNS 固定连接，不使用通配域名。

## 切换和回退

1. 等待现有 Image2 / Image2.5 任务全部结束，再切换路由或部署名，避免旧 WaveSpeed 任务恢复时走错查询通道。
2. 填写以上环境变量，发布 AIEND 和 backend 的代码，并重启 AIEND、backend 及 generation worker。容器部署需重建/重建容器以加载新代码和环境变量；只改文件不会更新运行中的进程。backend 的修改为这四个模型保留同步生成所需的等待时间。
3. 正式部署后分别对 Image2 / Image2.5 做一次文生图和一次参考图编辑，检查作品落库、追踪 ID 和 Azure 用量。文末的适配器实测不替代部署后的完整用户任务验证。
4. 回退时同样先等待任务结束，将两个 `GPT_IMAGE_*_PROVIDER` 改回 `wavespeed` 并重启 AIEND。

这是 AIEND 环境变量级别的接入切换；前端模型编码、模型可见性、用户计费规则均保持原状。管理后台模型行的服务商归属和原供应商成本不会自动修改，正式运营前应单独校准，不能将原 WaveSpeed 成本当作 Azure 账单。生成结果中的 `provider_name` 会记录 `azure_openai`，`model` 记录实际部署名。

## 请求与能力

四个现有模型编码保持不变：`gpt-image-2-text-to-image`、`gpt-image-2-image-edit`、`gpt-image-2-5-text-to-image`、`gpt-image-2-5-image-edit`。

文生图通过 `POST /openai/deployments/{deployment}/images/generations` 发送 JSON；编辑通过同一路径下的 `/images/edits` 发送 multipart 图片。使用 `api-key` 请求头认证，结果中的 Base64 交给现有后端 OSS 持久化流程。

- 保持当前产品每次生成一张图。Image2 使用 low / medium / high；Image2.5 保持当前 medium 入口。
- `1k` / `2k` / `4k` 和比例转换成 Azure 接受的像素尺寸；两边按 16 像素步长向下取整，最长边不超过 3840，总像素不超过 8,294,400。例如 4k 的 16:9 为 3840×2160，1:1 为 2880×2880。4k 表示分辨率档位，不承诺每边 4096。
- 省略 size 和 ratio 时交由 Azure `auto` 决定；只指定 size 时默认正方形。直接请求 AIEND 也可传符合限制的 `宽x高`。
- 编辑最多 16 张参考图，每张小于 50 MiB，总输入最多 100 MiB。参考图需为公网 HTTPS；复用现有带 DNS 固定、重定向校验和下载上限的下载器。PNG/JPEG 保留原始字节，WebP 无损转 PNG 后上传。
- 不支持 negative_prompt、seed、guidance_scale、水印和任意 provider_options；本次未新增蒙版编辑入口。
- Azure 请求读取超时为 600 秒；backend 对这四个模型提交最多等待 1900 秒（含参考图下载和内部转发）。同步等待会占用 worker，批量吞吐需结合配额规划。
- 不自动跨供应商回退，不自动重发付费 POST；超时、认证、限额、服务异常及无效响应返回明确错误，避免不确定结果被重复提交。

离线验证：从仓库根目录运行 `PYTHONPATH=. .dev/venv/bin/pytest -q tests/azure_openai/test_azure_images.py`。测试使用模拟 HTTP 响应和测试密钥，不发送真实 Azure API Key，不调用真实出图接口。

## 真实调用验证（2026-09-29）

用户更新 `.env` 并授权消耗测试后，按真实配置通过 `ImageService.submit_job`、模型工厂及 Azure Provider 调用，文生图和编辑全部验证成功。Image2.5 实际配置为 **Sunburst**，没有改为 Flare，也没有验证 Flare。

| 部署 | 操作 | 成功调用耗时 | 结果 |
| --- | --- | --- | --- |
| gpt-image-2 | 文生图，low | 18.77 秒 | HTTP 200，1024×1024 PNG |
| gpt-image-2 | 参考图编辑，low | 19.77 秒 | HTTP 200，1024×1024 PNG |
| gpt-image-2.5-sunburst | 文生图，medium | 74.95 秒 | HTTP 200，1024×1024 PNG |
| gpt-image-2.5-sunburst | 参考图编辑，medium | 80.86 秒 | HTTP 200，1024×1024 PNG |

共调用 Azure 六次：四次成功输出，两次 Sunburst 返回 `429 / EngineOverloaded`。每个遇到拥堵的操作仅手动重试一次后成功；没有自动循环重试。图片已进行 Base64 解码、PNG 解码及尺寸检查，编辑图片目视确认红色杯子变为蓝色。Sunburst 当前可用，但测试期间存在间歇性服务拥堵，无法保证每次请求一次成功。

实测修复：

- 自有 OSS 参考图在本机 Fake-IP DNS 下被公网 IP 检查误拦截：增加精确可信域名配置，当前 `.env` 已加入自有 OSS 域名；真实下载、multipart 上传及 Azure 编辑均通过。没有放开任意内网地址、TLS 证书检查或重定向。
- `EngineOverloaded` 之前被统一提示为配额/限流：现在明确提示模型服务繁忙，并保留 Azure 错误码和请求 ID，不返回原始敏感错误内容。

针对性离线检查 **15 passed**。真实返回记录（含用量、请求 ID，不含密钥或签名 URL）保存在 `output/azure-openai-smoke/results.jsonl`，四张图片保存在同目录。临时参考图片从本次生成结果上传到 OSS 独立诊断路径，测试结束后清理。

本轮验证覆盖模型适配器真实调用、参考图 OSS 下载以及生成图片解码；未创建用户计费任务、未验证数据库作品落库或整套前端流程，未重启正在运行的服务。运行中的 AIEND 需重启才能加载本轮代码和新增环境变量；此前 backend 等待时间修改同样需部署到 backend/worker。
