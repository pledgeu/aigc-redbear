# 站点部署与运行

从 [GitHub 主分支](https://github.com/pledgeu/aigc-redbear/tree/main) 选择已验证的提交，记录版本。示例使用 `example.com`、`www.example.com` 和 `admin.example.com`，部署前将根域名统一替换为自己的域名。示例服务目录为 `/srv/app`，Compose 项目名为 `app`。

## 运行布局

| 入口 | 目录或服务 |
| --- | --- |
| 主站 `/` | `/srv/app/www/` |
| 画布 `/canvas/` | `/srv/app/www/canvas/` |
| 管理端 `https://admin.example.com/` | `/srv/app/admin/` |
| 公共、画布、管理 API | 分别监听 `127.0.0.1` 的 28001、28002、28005 端口 |
| AIEND、PostgreSQL、Redis、Celery | Compose 内部网络，数据库和缓存使用专属卷 |

### 前端构建

使用 `.nvmrc` 指定的 Node.js 版本。进入 `applications/hidata_frontend` 下的各应用目录，分别执行 `npm ci`。在构建环境中设置以下变量，示例值对应网关的域名。

| 应用 | 构建变量 | 构建命令 |
| --- | --- | --- |
| `hidata_common_frontend` | `VITE_CANVAS_APP_URL=https://example.com`、`VITE_ADMIN_APP_URL=https://admin.example.com` | `npm run build` |
| `hidata_canvas_frontend` | `VITE_COMMON_APP_URL=https://example.com` | `npm run build -- --base /canvas/` |
| `hidata_manage_frontend` | `VITE_MAIN_APP_ORIGIN=https://example.com` | `npm run build` |

三个应用都用 `VITE_APP_ENV=production`。需要跨子域共享语言设置时，统一设置 `VITE_LOCALE_COOKIE_DOMAIN=example.com`。按各自的 `.env.example` 关闭 mock、访客预览和集成演示。主站使用 `VITE_PRIVATE_PREVIEW=false`、`VITE_SMS_LOGIN_ENABLED=false` 和 `VITE_MODEL_OFFERS_ENABLED=false`。主站和画布的在线支付入口默认关闭，`VITE_PAYMENTS_ENABLED=false`。

将各应用 `dist` 内的文件放入对应目录，先放置主站，再加入画布。管理端单独存放。为便于回退，可在 `/srv/app/releases/` 下按提交建立独立版本目录，用 `www`、`admin` 和 `source` 软链接指向当前版本。

## 首次安装

1. 准备 Docker、支持可选环境文件的 Docker Compose 2.24 或更新版本、PostgreSQL 16 与 Redis 7 镜像。从仓库根目录构建后端运行镜像。

   ```sh
   docker build -f deploy/app/Dockerfile -t app-runtime:20261218 .
   ```

2. 将 `deploy/app/compose.yaml` 和可执行的 `deploy/app/init-db.sh` 放到 `/srv/app/`。在 `/srv/app/source/` 内保留仓库相对路径，包含 `applications/hidata_backend/`、`applications/hidata_aiend/`、`applications/shared/`、`deploy/app/database/` 和 `scripts/check_generation_env.py`。容器以 UID 10001 只读挂载该目录，需有读取权限。可在服务目录的 `.env` 中设置 `APP_IMAGE` 和 `APP_REDIS_IMAGE`。

3. 在新环境的源码根目录执行配置生成器，使用实际根域名。它会在目标主机本地创建数据库、缓存、应用、AIEND 和初始管理员配置，目录权限为 700，文件权限为 600。生成器遇到已存在的凭据会退出。随后按下文配置模型服务和私有存储。

   ```sh
   python3 deploy/app/configure.py deploy/env/hidata_backend.env.example /srv/app/private --domain example.com
   ```

4. 切换到 `/srv/app`，启动数据库和缓存并初始化。`init-db.sh` 在首次创建 PostgreSQL 数据卷时创建 `app` 用户和同名数据库。初始管理员凭据只传给一次性初始化容器。

   ```sh
   docker compose up -d --wait postgres redis
   gateway=$(docker network inspect app_default --format '{{(index .IPAM.Config 0).Gateway}}')
   test -n "$gateway" && printf 'FORWARDED_ALLOW_IPS=%s\n' "$gateway" >> private/app.env
   (
     set -a
     . ./private/bootstrap.env
     docker compose run --rm -T --no-deps -e APP_ADMIN_ACCOUNT -e APP_ADMIN_PASSWORD bootstrap
   )
   docker compose up -d
   docker compose ps
   ```

5. 检查服务状态、管理员登录、用户权限、模型目录、报价、画布保存和作品广场。确认管理员能够登录后，更换初始密码并移除 `private/bootstrap.env`。静态文件、源码和版本控制均应与私有配置目录分开。

## 数据库初始化与升级

新环境只在独立空库中初始化。脚本创建公共、画布、AI 和管理四个业务 schema，共 52 张表和一个权限兼容视图。初始内容包括免费套餐、默认计价策略、RedBear Hub 服务商和可选管理员。详见[数据库说明](deploy/app/database/README.md)。

升级同一应用的 v1 库前，单独备份数据库并用 `pg_restore -l` 核对备份目录。暂停新任务并等待已提交任务结束。切换 `source` 后，在 `/srv/app` 执行 `docker compose run --rm -T --no-deps bootstrap`。脚本在事务内升级至 v2，检查模型列和版本，保留账号、权限及历史任务。检查 `hidata_common.app_schema_version` 和应用功能后再切换流量。

## 网关与证书

按[单站网关说明](deploy/nginx/README.md)配置 Nginx。首次申请证书时先加 `--acme-only` 生成 HTTP 配置，准备 `/var/www/app-acme` 下的验证文件目录。为主域、www 及管理域名[签发证书](deploy/certificates/README.md)后，使用以下命令生成账号密码登录模式的 HTTPS 配置。

```sh
python3 deploy/nginx/render.py --domain example.com --www --admin --port-prefix 28 --password-only --ipv4-only
```

生成器将配置写到标准输出。安装后确认 `nginx -t` 通过，再平滑重载，检查 HTTPS、登录回跳、画布资源和 API 分流。管理 API 通过管理域名提供。

Nginx 覆写转发地址，应用根据客户端 IP 限制登录与注册频率。公共服务的 `FORWARDED_ALLOW_IPS` 只填写当前 Compose 网络的网关地址，重建网络后复核该值并重新创建相关应用容器。

### 主机已有 Caddy 时

新站点首次运行 `configure.py` 时传入 `--domain aigc.redbearai.com --admin-domain admin-aigc.redbearai.com`。已有站点只更新 `private/app.env` 中管理端网址和允许的来源，将 `COOKIE_DOMAIN` 留空。主站构建设置 `VITE_ADMIN_APP_URL=https://admin-aigc.redbearai.com`，管理端设置 `VITE_ADMIN_LOCAL_LOGIN=true`。两个域名各自登录，语言 Cookie 也使用当前主机范围。切换后如遇旧会话，请清理原站点 Cookie 并重新登录。

本项目的服务器目录为 `/srv/aigc-redbear`，Compose 项目名为 `aigc-redbear`。将 `deploy/app/compose.caddy.yaml` 安装为该目录的 `compose.override.yaml`，沿用独立的数据库卷和回环 API。先生成 Nginx 配置，再用容器检查它。

```sh
python3 source/deploy/nginx/render.py --domain aigc.redbearai.com --admin --admin-domain admin-aigc.redbearai.com --port-prefix 28 --password-only --behind-caddy > gateway.conf
docker compose run --rm -T --no-deps gateway -t
docker compose up -d gateway
```

Nginx 只监听 `127.0.0.1:28080`。主机上的 Caddy 负责公网 TLS，保留原站点，每个已解析的域名加入下列站点块。先备份并验证网关配置，再平滑加载。管理域名需要单独的 DNS 记录。

```caddyfile
aigc.redbearai.com {
    reverse_proxy 127.0.0.1:28080
}
admin-aigc.redbearai.com {
    reverse_proxy 127.0.0.1:28080
}
```

更换 `www`、`admin` 或 `source` 软链接后重新创建挂载目录的容器。回退时使用原版本软链接和镜像，不删除数据卷。

### 本机私有素材

使用本机卷时，先在 Compose 所在目录执行 `sudo install -d -m 0700 -o 10001 -g 10001 media`，仅 common 和 worker 挂载该目录。创建权限为 0600 的 `private/media.env`，设置 `APP_MEDIA_STORAGE_DIR=/var/lib/app/media`、`APP_MEDIA_PUBLIC_URL=https://aigc.redbearai.com`，并为 `APP_MEDIA_SIGNING_KEY` 单独生成至少 32 字节的随机密钥。重建两个服务使配置生效。不要静态公开素材目录。登录用户按所有权读取原文件和缩略图，模型只通过 10 分钟有效的单文件签名链接获取输入。上游网关也应避免记录该请求的查询参数。

发布、回退和备份时保留 `media`、数据库和私有配置，监控剩余空间。恢复时一起恢复文件和对应数据库快照。删除卷或取消挂载会影响已有素材的访问。

## 账号与积分

用户可以在主站 `/login` 注册，也可由管理员在管理端 `/users` 创建。账号长度为 3 至 100 个可见字符，不含空白。注册密码为 6 至 128 个字符。管理权限由账号白名单 `ADMIN_ALLOWED_ACCOUNTS` 和用户角色共同控制。新注册用户默认为普通用户，免费套餐初始为 0 积分。管理员可在开户时设置初始积分，后续调整可查阅积分账单。

生成器默认关闭短信、在线充值、支付宝和微信支付。`SMS_AUTH_ENABLED`、`ALIPAY_ENABLED`、`WECHAT_PAY_ENABLED`、`PAYMENT_GATEWAY_REQUIRED`、`PAYMENT_MOCK_ENABLED` 和 `PAYMENT_SANDBOX_ENABLED` 均为 `false`。启用对应功能时，同步配置[后端参数](deploy/env/README.md)、渠道回调、前端开关和网关规则。

## RedBear Hub 模型服务

- 使用测试密钥前，在 `private/app.env` 设定 `APP_GENERATION_TEST_USER_ID` 为唯一获准测试的普通用户数字 ID，重建 common 与 worker，验证其他账号无法报价后再启用密钥。此项为空或格式错误会拒绝所有生成，未设置时不限制账号。测试结束后先移除 AIEND 密钥并将积分表设为 `{}`，再重建 AIEND。
- 公共后端、画布、管理端、后台任务和 AIEND 统一设置 `APP_MODEL_PROVIDER=redbearhub`。应用只向选定网关派发，不做跨供应商重试。新站点不需要原先的独立开发者控制台，保持 `VITE_HISPEED_ENABLED=false`。
- 在服务器的 `private/aiend.env` 保留生成的内部鉴权，填写 `REDBEARHUB_BASE_URL=https://www.aicrb.com/v1` 和 `REDBEARHUB_API_KEY`。令牌只供 AIEND 使用。模型目录与聊天走 `/v1/models` 和 `/v1/chat/completions`，原生媒体路径从同一域名根路径拼接。切换域名时为新网关单独签发令牌。
- `REDBEARHUB_MODEL_POINTS_JSON` 是按模型 ID 配置的单次基础积分 JSON 对象。默认 `{}` 禁止生成。使用正整数，键为去掉 `redbearhub-` 的本地模型代码。例如 `qwen3.6-flash`、`happywan`、`kling-image-4.0`。启用前按模型授权、输出数量、时长和分辨率上限核算成本。站内按每次任务固定计费，管理端可设售价倍率。此项不限制上游实际消费，也不代表上游返回的真实账单。
- 重建 `aiend` 容器，管理端在「AI 中心 → 模型管理」同步 RedBear Hub 模型。接口为 `POST /api/admin/aiproviders/redbearhub/sync`，后台任务每 5 分钟同步一次。保留启停与可见性设置。已配置令牌时只收录本站有对应请求适配器且授权目录包含的模型。鉴权被拒时清空可用目录，网络异常时保留上次成功的目录。未配置令牌时可离线浏览适配清单。
- 对话支持 Qwen 3.6 Flash。媒体适配包含可灵图片和视频、HappyHorse、HappyWan、MAGI-2、Seedance。各网关实际开放的路由可能不同，目录可见性无法保证所有原生路径可用。视频和图片提交后按原任务号查询，不重新发起结果不明的计费请求。引用素材和生成结果持久化需先配置私有存储。
- 公网前逐一验证计划启用的模型，先从一条低用量任务检查授权、计费、媒体存储及展示。测试令牌不要用于开放访问。替换令牌前等待已受理任务结束。

## 可选的阿里云 OSS 存储

如选择 OSS，先准备独立的阿里云 OSS 私有存储桶。使用本机卷的站点无需为画布上传和生成配置 OSS。允许主站、www 和管理端的实际 HTTPS 来源发起 GET、PUT、HEAD 请求，开启 `Vary: Origin`，按需设置预检缓存。给应用专用 RAM 用户授予项目路径 `hidata_ai/*` 的 `oss:GetObject`、`oss:PutObject` 和 `oss:DeleteObject` 权限。

在 `/srv/app/private/oss.env` 填写实际密钥、地域、存储桶和 HTTPS 地址，文件权限为 600。

```dotenv
ALIYUN_OSS_ACCESS_KEY_ID=
ALIYUN_OSS_ACCESS_KEY_SECRET=
ALIYUN_OSS_PRIVATE=true
ALIYUN_OSS_REGION=
ALIYUN_OSS_BUCKET=
ALIYUN_OSS_ENDPOINT=
ALIYUN_OSS_DOMAIN=
ALIYUN_OSS_PUBLIC_ENDPOINT=
```

使用区域域名时，`ALIYUN_OSS_ENDPOINT` 设为区域服务地址，`ALIYUN_OSS_DOMAIN` 设为带桶名的 HTTPS 地址。使用已绑定至 OSS 并持有有效证书的独立素材域名时，将 `ALIYUN_OSS_PUBLIC_ENDPOINT` 和 `ALIYUN_OSS_DOMAIN` 设为该域名。素材域应与主站会话 Cookie 隔离。页面保存受鉴权的素材路径，访问时按归属签发临时链接。

只有 `common`、`manage` 和 `worker` 加载 `oss.env`。新环境可先验证登录，上传前需完成存储配置。更新后在服务目录执行 `docker compose up -d --no-deps --force-recreate common manage worker`，验证上传、签名读取、缩略图、分段下载和删除。

## 回退

切换版本前，备份站点配置、私有环境和数据库，记录上一版镜像与软链接目标。回退时暂停新任务并等待已提交任务结束，将静态资源与 `source` 链接切回上一版，恢复匹配的镜像和配置，重新创建应用容器，检查端口、登录和权限，再恢复网关。保留数据库与缓存卷。涉及数据库版本变更时，先保全备份后新增的任务和流水，再按独立备份恢复并核对。
