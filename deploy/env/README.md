# 后端环境配置

`hidata_backend.env.example` 按 Ubuntu 24.04 单机和 `example.com` 根域配置，匹配网关的 `--port-prefix 28`。部署时将示例根域名替换为实际域名。容器部署可用 `deploy/app/configure.py` 的 `--domain` 参数同步配置登录、支付回调、Cookie、CORS 和前端地址。按实际网络填写服务地址，单独提供数据库、Redis、队列、对象存储、签名密钥和管理员白名单。支付、短信按需配置。RedBear Hub 密钥只在 AIEND 的独立环境配置，见[模型服务说明](../../DEPLOYMENT.md#redbear-hub-模型服务)。不要提交包含凭据的文件。

公共后端读取 `applications/hidata_backend/hidata_common_backend/.env`，进程变量优先。同名设置以对应环境的 `DEV_`、`TEST_`、`STAGING_`、`PROD_` 前缀值优先。示例未填写的密钥会令环境预检失败。网关及同源素材见[网关说明](../nginx/README.md)。

Windows 开发脚本使用当前项目的 `.dev\venv\Scripts\python.exe`，也可通过 `HIDATA_DEV_PYTHON` 指定解释器。启动前自行准备 Redis，设置 `CELERY_BROKER_URL`，启动脚本会检查连接。需要隧道时由开发者另行建立与关闭。

## 生产环境

- 公共后端使用 `127.0.0.1:28001`，AIEND 使用 `127.0.0.1:28000`，画布与管理后端分别使用 `28002`、`28005`。每项服务按自己的示例配置，监听地址限定为本机回环。
- 画布配置 `SERVICE_PORT=28002`、`HIDATA_COMMON_BACKEND_URL=http://127.0.0.1:28001`、`JWT_JWKS_URL=http://127.0.0.1:28001/.well-known/jwks.json`、`HIDATA_AIEND_SERVICE_URL=http://127.0.0.1:28000`。使用生产签名密钥，保持相同的签发方及正确的服务受众，关闭所有模拟开关。
- 默认公开地址和支付回调基址为 `https://example.com`。启用 `api.example.com` 后可按需修改 `PAYMENT_PUBLIC_BASE_URL`，同步支付渠道配置。主域、www 及管理端共用登录时，核对所有子域均可信，再配置 `COOKIE_DOMAIN=.example.com` 和实际使用的 HTTPS 来源。管理端另有 `ADMIN_CORS_ALLOWED_ORIGINS`。
- 其他站点如已运行 Redis、数据库或任务队列，请使用独立实例或隔离的数据库、凭据和队列，避免互相消费任务。

## 本地预检

从仓库根目录按配置覆盖顺序传入实际文件路径，选择对应的队列类型。

```sh
.dev/venv/bin/python scripts/check_generation_env.py --env-file /private/service.env --queue celery
.dev/venv/bin/python scripts/check_generation_env.py --env-file /private/shared.env --env-file /private/backend.env --queue redis-stream
```

预检只读取指定文件，不连接服务、不打印配置值，也不会启动应用。它检查签名密钥、基础设施必填项、生产安全开关和任务队列设置。变量插值不会自动展开，请提供最终生效的值。

`CELERY_DISPATCH_RECOVERY_GRACE_SECONDS` 用于尚在等待投递的任务。`GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS` 控制任务超出硬时限后的额外等待时间，默认 300 秒。两者分别生效。
