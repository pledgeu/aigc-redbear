# Azure GPT-6 Astra 与 RayiX MiniMax H3

## 入口与当前状态

| 模型入口 | 本站 编码 | 供应商部署/模型 | 状态 |
| --- | --- | --- | --- |
| GPT-6 Astra | `gpt-6-astra` | Azure `gpt-6-astra` | 2026-09-29 一次真实文本调用成功，返回版本 `gpt-6-astra-2026-09-03`，输入 25、输出 8 Token |
| RayiX MiniMax H3 | `rayix-minimax-h3` | RayiX `MiniMax-H3` | 独立 Key 实测成功，当前数据库已启用；仅开放实测768P档位 |

前端模型选择、AIEND 路由、异步视频轮询、参考素材和计费配置已接通。
RayiX H3 沿用现有 H3 的4–15秒、首尾帧及多模态参考约束；当前只开放768P。
2026-09-29实测发现RayiX的2K请求虽在查询中回显2K，成品仅1344×768，因此暂停该通道2K入口；MiniMax官方通道不变。
尚未执行线上代码部署或服务重启。

## 环境变量模板

填写于 `applications/hidata_aiend/.env`。已有密钥无需重复填写；实际密钥不要提交到 Git。

```dotenv
# Azure 图片与文本共用同一资源的 endpoint/key
AZURE_OPENAI_ENDPOINT=https://<resource>.cognitiveservices.azure.com
AZURE_OPENAI_API_KEY=<已有 Azure API Key>
AZURE_OPENAI_TEXT_API_VERSION=2024-12-01-preview
AZURE_OPENAI_ASTRA_DEPLOYMENT=gpt-6-astra

# RayiX H3 使用独立的新成员 Key；Seedance 的 RAYIX_API_KEY 保持原配置
RAYIX_ENDPOINT=https://open-api.ruiyiqx.com/rxai/open
RAYIX_MINIMAX_H3_API_KEY=<新的 MiniMax H3 成员 API Key>
RAYIX_MINIMAX_H3_MODEL=MiniMax-H3
```

H3 的提交、轮询与余额诊断均使用独立 Key；未填写时明确报配置缺失，不会回退使用 Seedance Key。
直接 MiniMax 官方通道的 `MINIMAX_H3_API_KEY` 与此配置不同，不需替换。

文本 API 版本独立于图片的 `AZURE_OPENAI_API_VERSION`。
Azure Astra 提供文本与参考图输入、文本输出；外部参数 `max_tokens` 映射为
`max_completion_tokens`，包含推理 Token，最高 128000。默认 8192、思考强度 low；
当前 Chat Completions 通道开放 low/medium/high。暂不提供工具调用、流式输出或 max 思考强度。

## 注册与后续启用

以下命令从仓库根目录运行。使用部署环境实际的 Python 虚拟环境，并在部署新版代码后重启 AIEND、后端和相关 worker。

```sh
# 只预览两个模型的变更
PYTHONPATH=. .dev/venv/bin/python applications/hidata_backend/hidata_common_backend/scripts/configure_astra_rayix_minimax.py

# 登记 Astra，登记但暂不启用新的 RayiX H3
PYTHONPATH=. .dev/venv/bin/python applications/hidata_backend/hidata_common_backend/scripts/configure_astra_rayix_minimax.py --execute

# RayiX 已开通且新 RAYIX_MINIMAX_H3_API_KEY 填写并生效后启用
PYTHONPATH=. .dev/venv/bin/python applications/hidata_backend/hidata_common_backend/scripts/configure_astra_rayix_minimax.py --execute --enable-rayix
```

脚本只操作这两个模型及对应 Provider。它会从**运行环境数据库**复制 `minimax-h3`
完整的 `pricing_config` 到 `rayix-minimax-h3`，覆盖报价、结算、参考素材加价及成本口径，
不修改源 H3 价格。RayiX默认分辨率为768P，使用源H3相同档位价格；缺少768P报价或结算价格时脚本停止，避免套用2K价格。
每次执行都会重新复制现行 H3 价格；未来调整 H3 后，可重新执行以同步。
重跑默认命令不会关闭已经启用的 RayiX H3，也不会覆盖已配置的 Astra 价格或已有模型的访问控制。

Astra 初始成本按 Azure Global Standard 短上下文官方价格配置：每百万 Token 输入 10 USD、
缓存读取 1 USD、缓存写入 12.50 USD、输出 50 USD，继续使用平台现有汇率和毛利政策。
保留上游原始 usage，并为计费单独分离缓存写入 Token，避免与普通输入重复计算。
这不是百万上下文聊天/Agent 入口；当前统一文本协议仍有提示词和参考图数量限制，
后续扩展长上下文时需同步扩展分档计费。

## 错误处理与验证

- Azure SDK 不自动重试付费请求；连接中断或超时不自动重新生成。
- RayiX 成员未授权会返回明确的配置错误；H3 提交结果不确定或缺少任务 ID 时停止自动重复提交。
- 已完成 Astra 最小真实文本测试；RayiX Seedance 2.0和H3均通过真实生成、视频下载和统一状态接口回读。详见 `docs/rayix-live-verification-20260929.md`。
- 20项定向测试覆盖参数转换、路由、视频提交/轮询、usage、授权失败、独立Key、不确定提交与分辨率限制；前端 TypeScript 检查通过。

接口依据：[RayiX 控制台文档](https://rayix.ruiyiqx.com/#/docs)、
[Azure 推理模型文档](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/reasoning)、
[Azure GPT-6 定价](https://azure.microsoft.com/en-us/blog/gpt-6-astra-sol-and-luna-for-production-agents-in-microsoft-foundry/)。
