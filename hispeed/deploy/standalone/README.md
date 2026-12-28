# 可选独立模型平台

此目录不参与主站部署。单独使用时需自行指定域名与服务资源。

## 邮箱注册

独立站在 2026-12-13 增加邮箱注册。登录 API 使用 SMTP 发送验证码，沿用原有用户、免费套餐、钱包和默认应用。邮箱账号转为小写并保留点号与加号标签。联系邮箱不会赋予登录权限。后台手动调分时请复制用户的完整账号。

首次部署在本机受保护的 `env/backend.env` 设置 `HISPEED_EMAIL_AUTH_ENABLED=true`，填写 `EMAIL_HOST`、`EMAIL_PORT`、`EMAIL_HOST_USER`、`EMAIL_HOST_PASSWORD` 和 `DEFAULT_FROM_EMAIL`。`EMAIL_USE_SSL` 与 `EMAIL_USE_TLS` 二选一。可设置 `HISPEED_EMAIL_DAILY_LIMIT`，默认全站每天 1000 封。首次初始化为独立站生成专用 `HISPEED_EMAIL_CODE_HASH_SECRET`，只把发信配置和该密钥写入 `private/backend.env`。示例文件默认关闭邮箱注册。新站单独配置邮件服务，不需要 主站的 API 或数据库。

已有站点升级时保留原文件，在受保护的副本上添加以上设置和至少 32 字节的独立随机密钥。保留数据库、JWT、会话密钥和应用密钥。不要重新初始化。更新业务和管理 API、静态资源及 Nginx 登录限流配置。启用前用 `verify.py` 附加 `--require-email` 检查配置。该命令不发验证码，送达和注册仍需使用实际收件箱验证。

邮箱启用后，`GET /api/auth/sms/config` 的 `email_registration` 为真。`POST /api/auth/email/code` 接收邮箱和已同意协议的标志。验证码有效期 10 分钟，同一地址 60 秒后可重发，5 次错误后失效。`POST /api/auth/register` 接收 `email`、`code`、`password` 和 `agreed_to_terms`。`POST /api/auth/login` 继续使用 `account` 和 `password`。配置不完整时不放开免验证注册。原站协议中对手机号及实名的表述仍需运营复核。

## 版本和依赖

| 项目 | 已部署标识 |
| --- | --- |
| 现用静态版本 | /opt/hispeed/releases/20261214-limits-media-v1，SHA256SUMS 文件摘要 4ac5634c759976088eee048dab9632b1e23707e801c9ea481670f34b64060048 |
| 生成 Worker | hispeed-split:20261214-worker20-v1，Linux amd64 镜像 ID sha256:942f4ff9d3021a1167377a5f52871bf2776d2219942b614c02ef2bf47707d832。20 个执行槽，需要 FFmpeg、FFprobe 和 libmp3lame |
| 业务 API、管理 API、上一版生成 Worker | hispeed-split:20261214-limits-media-v1，Linux amd64 镜像 ID sha256:0bff5a13b815231421e7258a903b4bf9e75896e5c6b30a3ba4466f4ba94ea07b |
| 上一版静态资源 | /opt/hispeed/releases/20261213-email-v1，SHA256SUMS 文件摘要 c2c1596c3cee107a7163c0e0eb705b507a341be84b16567f7a1a241b86b86b57 |
| 上一版业务 API | hispeed-split:20261213-email-v1，Linux amd64 镜像 ID sha256:fdbc93246699695ad7d7fb546c9ddb62d57ccbf2d2311205cc88d970c7bf7744 |
| 上一版管理 API | hispeed-split:20261213-email-v2，Linux amd64 镜像 ID sha256:01d498520cf17344e96364e709b0a4408b74aeb05fd2ad144df32ee94e08f057 |
| 首次发布静态版本 | /opt/hispeed/releases/20261213-standalone-v1，SHA256SUMS 文件摘要 1f5ccf5444b6dded05817264109458da4e2b9e2600a792a6b221d1d85eb86a26 |
| 静态归档 | /opt/hispeed/backup/standalone-web-v1.tgz，SHA-256 d1c0cbafd7bca3bf4703225edb8e4d2a89e7ab3cf7aec4d14539519097fba517 |
| AIEND、维护、Webhook、Beat 运行镜像及上一版生成 worker | hispeed-split:20261213-standalone-v2，Linux amd64 manifest sha256:ca2cdfa070e9c8d62b26ff06e537d8bee5bde9bc0ece642cdb1fc9ee8f81ac75 |
| 应用归档 | /opt/hispeed/stack/import/production-v2.tgz，SHA-256 81847f66c3539bbf556628c4eee3a7a1c618dcde20fc4b68d682d6a668b38a45 |
| 数据服务 | [镜像锁](../images.lock.json) 中 linux/amd64 摘要。广州不能直连 Docker Hub，PostgreSQL 从镜像站按平台摘要拉取，Redis 和应用镜像在本机构建或拉取后通过 SSH 导入并核对 |
| 服务目录 | /opt/hispeed/stack，配置与私有模型快照位于 private/，文件权限 0600。身份按 API、管理、worker、AIEND、初始化和 Compose 分开 |
| 数据备份 | /opt/hispeed/backup/standalone-prelaunch.pg 和 standalone-postlaunch.pg，pg_dump 自定义格式，已用 pg_restore --list 复查目录。未演练整库灾难恢复或配置异地定时备份 |

前端、后端和各 Python 角色使用同一个独立目录，无父仓库运行时依赖。保持 Python 导入命名空间和原客户端存储键。应用镜像使用 Python 3.12、FFmpeg、requirements-build.lock 和 requirements.lock 的哈希安装，非 root 用户 UID 10001，只读根文件系统。管理端同域路径使用 /admin/，API 保留 /api/admin/ 前缀。Nginx 重写 X-Forwarded-For，应用只信任独立 Docker 网关。网段 172.30.247.0/24 必须与目标主机路由互不冲突，变更时同步调整 HISPEED_PROXY_IP。

## 新服务器构建

使用 Node 24.14.0，分别在 frontend/ 和 admin/ 运行。首行块用于用户端，第二块用于管理端。

~~~sh
npm ci
node --experimental-strip-types --test tests/*.test.mjs
VITE_HISPEED_HIDATA_AUTH=false VITE_HISPEED_COOKIE_PREFIX=hispeed_ VITE_HISPEED_MULTIPART_UPLOAD=true npm run build
~~~

~~~sh
npm ci
node --experimental-strip-types --test tests/*.test.mjs
VITE_HISPEED_COOKIE_PREFIX=hispeed_ VITE_HISPEED_ADMIN_BASE=/admin/ npm run build
~~~

下面的命令在独立包根目录执行。生成配置需要 python-dotenv、cryptography 和已有的受控私有输入。纯源码包不含第三方密钥。首次安装时准备 .env 中与目录相配的供应商主密钥、database/catalog.private.json、env/backend.env 的短信、OSS 和支付配置，以及 env/aiend.env 中需要的原生模型配置。prepare.py 只为新库生成初始密钥。迁移正在服务的站点时保留原 private/ 和数据库，省略 --init-private。

~~~sh
VERSION=20261214-worker20-v1
DOMAIN=hispeed.example.org
.venv/bin/python deploy/standalone/prepare.py .runtime/new-site --domain "$DOMAIN" --version "$VERSION" --init-private
docker buildx build --platform linux/amd64 --load -f deploy/Dockerfile.python -t "hispeed-split:$VERSION" .
docker pull --platform linux/amd64 postgres@sha256:5d522d0586817f1c679d9ae2c1952fc2989fefe65d48738982b48501c558f6ee
docker tag postgres@sha256:5d522d0586817f1c679d9ae2c1952fc2989fefe65d48738982b48501c558f6ee hispeed-split:pg-amd64
docker pull --platform linux/amd64 redis@sha256:e4ee3e03ce8f75471f40937a7c6b2b0e500390b6812fcdf5cb32c01295ded446
docker tag redis@sha256:e4ee3e03ce8f75471f40937a7c6b2b0e500390b6812fcdf5cb32c01295ded446 hispeed-split:redis-amd64
~~~

在目标服务器使用 Docker Engine 和 Compose 2.40 或兼容版本，安装上面三份核验过的镜像。把 new-site 下的版本目录放到 /opt/hispeed/releases/，其余配置放到 /opt/hispeed/stack/。后者只允许 root 进入。private/ 下除 compose.env 归 root 外，容器挂载文件及 database/ 应由 10001 读取。defaults/ 仅包含两个公开模板。静态目录只允许管理员写，Nginx 用户可读。先在版本目录运行 sha256sum -c SHA256SUMS。已有卷切勿重置。以下命令仅在服务器 stack 目录使用。

~~~sh
dc() {
  docker compose -p hispeed_prod --env-file private/compose.env --env-file images.env -f compose.yaml -f production.yaml "$@"
}
dc config --services
dc up -d --pull never --no-build
dc ps -a
curl -fsS http://127.0.0.1:18541/ready
~~~

安装对应站点证书后，将版本目录中的 preview.conf 单独链接到 Nginx 站点目录，仅在回环 19443 验收。用 SSH 将本机 29443 转发到该端口。核对站点来源后在本地执行以下检查。工具会签发并撤销一个测试 Key，不会发送短信、生成任务或支付。启用 closed.conf 时移除 preview.conf 链接，避免重复定义日志和限流区。当前版本的 closed.conf 已开放子域，只保留根域的拒绝规则。站点配置测试通过后再平滑重载。

~~~sh
.venv/bin/python deploy/standalone/verify.py .runtime/new-site/private/bootstrap.env ".runtime/new-site/$VERSION/web" --tunnel-port 29443
~~~

## 生成队列执行槽

独立生产配置只给 `worker` 使用 20 个 prefork 子进程。维护、Webhook 各用 2 个。只运行基础 compose.yaml 时沿用开发环境设置。执行槽决定每一时刻能处理的生成任务阶段数。等待上游异步结果的任务可能已释放执行槽，仍占用账号和应用在途名额。每个账号和应用的并发限制继续由[用户管理](https://hispeed.example.org/admin/users)控制。

广州站点在 stack/images.env 使用以下两项。新站若使用统一镜像，可省略 HISPEED_WORKER_IMAGE，默认跟随 HISPEED_IMAGE。**后续升级生成逻辑时要同步更新独立 Worker 标签**，或在统一镜像支持新命令后移除该项。使用旧版启动器时需配套旧版 production.yaml。

~~~sh
HISPEED_WORKER_IMAGE=hispeed-split:20261214-worker20-v1
HISPEED_GENERATION_CONCURRENCY=20
~~~

调整槽数时，修改 images.env 中已有的 HISPEED_GENERATION_CONCURRENCY。容器启动器允许 1 至 64 的整数，该范围只做输入校验。先核对可用内存、磁盘、数据库连接和活跃任务。用上文的 dc 函数执行 `dc config --quiet` 和 `dc up -d --no-deps --no-build --pull never worker`，让配置在容器重建后生效。检查 Worker 日志的并发、队列和 ready，结合 Celery inspect 查看实际进程、active、reserved、scheduled，监控 Redis 等待数与最老任务时长。

生成 Worker 使用每槽预取 1、延迟确认及 33 分钟优雅停机。子进程在任务完成时检查 384 MiB RSS 回收阈值，运行中的任务仍可能占用更多内存。数学库每进程限制 1 线程，CPU 争用时相对权重 512。媒体临时文件溢出到磁盘卷 `/app/.runtime/worker-tmp`，该目录仅供暂存，应监控可用磁盘并从长期备份中排除。处理异常残留前确认没有任务仍在使用。

用以下命令在 Linux Docker 环境做隔离并发验证。脚本从镜像启动器取得进程池参数，用文件队列向独立 Celery 测试应用发送同步任务。20 个不同子进程必须同时到达屏障并全部完成。测试不挂载用户数据、不访问生产队列和模型渠道。

~~~sh
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges:true --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
  --entrypoint /app/.venv/bin/python \
  --mount "type=bind,src=$PWD/deploy/standalone/check_worker_slots.py,dst=/probe/check_worker_slots.py,readonly" \
  hispeed-split:20261214-worker20-v1 /probe/check_worker_slots.py --root /app --expect 20
~~~

## 域名和服务器迁移

1. 先冻结新增写请求，等待生成、维护和通知任务完成。保留尚未完成的订单、第三方回调和 DNS 缓存窗口，安排原域名回调继续送达同一套账本。避免新旧服务器同时向两个钱包入账。
2. 迁移最新独立数据库、对应私有密钥、Redis 持久化数据和必要的 runtime 卷。相同 OSS 物理前缀随实例迁移。切换独立存储桶时先复制并核对对象及读写权限。不要对 主站的库执行 bootstrap 或独立升级脚本。
3. 用新域名重新生成静态配置，更新 AUTH_PUBLIC_BASE_URL、PAYMENT_PUBLIC_BASE_URL、CORS_ALLOWED_ORIGINS、两端前端地址、ALIPAY_NOTIFY_URL、ALIPAY_RETURN_URL、WECHAT_PAY_NOTIFY_URL，确认外部授权和 HTTPS。容器以只读文件挂载配置，替换文件后须重建对应容器。不要重新生成现有主密钥。
4. 先核对登录、旧 Key、模型目录、报价、GT 状态、余额和历史账单，然后切换 DNS。换域后浏览器需要重新登录，API 客户端调整 Base URL，保留已迁移的独立 Key。使用新域名时单独核对备案状态和证书续期。
