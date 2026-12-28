# V4 虚拟人像部署说明

生产 Compose 启动的是根目录 `hidata_backend`、`hidata_aiend` 和根目录
Generation/Recovery Worker；`applications` V8 目录不是当前生产入口。

本适配不会创建 V8 的 `ark_provider_accounts`、`ark_asset_groups`、
`ark_portrait_assets` 表：用户映射写入 V4 既有 `user_assets`，非敏感资产组
资料写入 `system_configs`。AK、SK、API Key 仍只能放在 AIEND 环境变量。

部署前先执行 dry-run：

```bash
python -m applications.hidata_backend.hidata_common_backend.scripts.configure_ark_portrait_assets_v4 \
  --volcengine-group-id "$HUOSHANFANGZHOU_VIRTUAL_PORTRAIT_GROUP_ID"
```

确认输出后再写入：

```bash
python -m applications.hidata_backend.hidata_common_backend.scripts.configure_ark_portrait_assets_v4 \
  --execute \
  --volcengine-group-id "$HUOSHANFANGZHOU_VIRTUAL_PORTRAIT_GROUP_ID"
```

Backend 容器启动命令也会幂等执行上述 `--execute` 配置步骤；手工 dry-run
用于部署前审阅。已有供应商配置不会被默认值覆盖。

移动云 AIEND 镜像构建时需要能访问移动云官方 SDK 下载地址，并配置
`ECLOUD_ACCESS_KEY_ID`、`ECLOUD_SECRET_KEY`、`ECLOUD_POOL_ID`。Oasis 与火山沿用
现有密钥环境变量。

代码、环境和 V4 配置就绪后，必须强制重建并重启 AIEND、Backend、全部
Generation Worker 和 Recovery Worker。只重启 API 会让旧 Worker 继续消费任务。

上传的 `CreateAsset` 是非幂等 POST，代码不会自动重试。若出现读超时或连接中断，
记录保留为 `UPLOADING`，随后通过安全的查询接口按稳定名称恢复，避免重复素材和
重复供应商成本。
