# 5ee46f33 功能迁入 develop：模型目录补齐

`20261027_production_catalog_bootstrap.sql` 是离线生成的增量目录，尚未执行。它使用 develop 的 `hidata_ai.ai_providers` / `hidata_ai.ai_models` 字段，覆盖合并后 AIEND registry 的默认模型和服务商唯一的模型编码，包含 `kimi-k3.1-pro`、`kling-4-0`、`ws-image-upscale`。

执行结果：仅插入缺失服务商和模型，所有新增行 `status=0`。`ON CONFLICT (code) DO NOTHING` 保留既有服务商绑定、非空或空价格、参数、状态和凭据。SQL 结尾列出服务商绑定冲突、未定价和禁用记录，不自动修正。不会自动更新全局积分策略。

新模型价格取自生产版本已迁入的 `runtime_model_pricing.py`，写入 `pricing_config` 后仍由 develop 数据库报价机制读取。没有该版本价格依据的模型保留 `{}`；尤其 `ws-image-upscale` 不沿用旧 Recraft 工具的价格。可灵 4.0 常量标记为预览价格，启用前需按业务配置复核。不能把源码常量当作运行时覆盖数据库价格的路径。

在目标 develop 数据库审阅执行 SQL 后，在管理页配置并启用对应 provider/model。AIEND 环境至少包括对应服务商凭据和 registry 的 `model_env`：Kimi 为 `MOONSHOT_KIMI_K31_PRO_MODEL`，Kling 为 `KELING_VIDEO_4_0_MODEL`，新版高清为 `WAVESPEED_IMAGE_UPSCALE_MODEL`（默认 `wavespeed-ai/image-upscaler`）。旧 `ws-image-upscale-crisp` 与新版 `ws-image-upscale` 是不同目录编码，不互相覆盖。服务商密钥不写入生成的 SQL。

从仓库根目录重新生成（只读源码、写 SQL，不连接数据库）：

```sh
.dev/venv/bin/python lab/postgresql/manual/generate_production_catalog.py --output lab/postgresql/manual/20261027_production_catalog_bootstrap.sql
```

需要 PyYAML。已用 develop `ModelPricingConfigSchema` 验证全部 45 条源版本价格配置可解析；实际供应商调用、生产价格审核及数据库执行不属于此次离线验证。
