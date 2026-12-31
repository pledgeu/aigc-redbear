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

三个应用都用 `VITE_APP_ENV=production`。需要跨子域共享语言设置时，统一设置 `VITE_LOCALE_COOKIE_DOMAIN=example.com`。按各自的 `.env.example` 关闭 mock、访客预览和集成演示。主站使用 `VITE_PRIVATE_PREVIEW=false`、`VITE_SMS_LOGIN_ENABLED=true` 和 `VITE_MODEL_OFFERS_ENABLED=false`。只有公共后端确认短信可用时主站才显示手机号登录。主站和画布的在线支付入口默认关闭，`VITE_PAYMENTS_ENABLED=false`。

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
python3 source/deploy/nginx/render.py --domain aigc.redbearai.com --admin --admin-domain admin-aigc.redbearai.com --port-prefix 28 --sms-login --behind-caddy > gateway.conf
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

### 主站短信登录

1. 首次部署或升级时根据当前依赖重建运行镜像，安装新版 `deploy/app/compose.yaml` 并保留原 Compose 项目名。使用 `--sms-login` 渲染网关，保留后台账号密码登录。确认公共服务启用了持久会话，已生成独立的 `SMS_CODE_HASH_SECRET`，数据库已完成初始化并存在 `hidata_common.phone_identities`。已有 v2 库无需执行迁移。
2. 在服务目录首次创建 `private/sms.env` 时运行 `test -e private/sms.env || install -m 600 source/deploy/env/sms.env.example private/sms.env`。该文件只注入 common，禁止将短信密钥写入前端、共享环境或仓库。模板须支持首次登录注册，并只接收一个 6 位验证码。填写 [短信配置示例](deploy/env/sms.env.example) 中对应服务的字段和已审核签名，将有效期设为与模板一致的 60 至 600 秒。
3. 阿里云普通短信选择 `SMS_PROVIDER=aliyun`，填短信专用 AccessKey、模板 Code 和验证码变量名。腾讯云选择 `SMS_PROVIDER=tencent`，填 SecretId、SecretKey、SDK AppID 和模板 ID。其他服务保持关闭。联调时确认短信额度与每日上限，配置齐全后将 `SMS_AUTH_ENABLED=true`，运行 `docker compose up -d --no-deps --force-recreate common`。
4. 主站 `GET /api/auth/sms/config` 应返回 `data.enabled=true`，管理端仍为 `false`。用授权测试号码完成一次实际收码、首次登录、初设密码和再次登录，核对用户 ID 一致，未额外赠送积分。既有数字账号或未验证的资料手机号发生冲突时，先核实原账号归属。
5. 暂停短信时将 `SMS_AUTH_ENABLED=false` 并重建 common。主站会隐藏短信入口，账号密码登录继续可用。仅使用短信、尚未设置密码的用户需等待恢复。整版回退同时恢复原镜像、软链接、Compose 和网关文件并重建对应容器，保留私有配置和已有绑定记录。

### Jeepay 统一支付

主站使用支付宝电脑网站支付 `ALI_PC` 和微信扫码 `WX_NATIVE`，生产配置为 `JEEPAY_WAY_CODES=ALI_PC,WX_NATIVE`。支付宝收银台在新标签页打开，微信二维码在本站展示。仅开放标准积分充值，1 元兑换 100 积分，沿用两年有效期。该入口不使用会员套餐、优惠券、加赠或邀请返佣。模型调用权限独立于支付权限。

支付宝按商户应用已开通的方式下单。优先使用 `ALI_PC`，保留旧版 `ALI_QR` 流水的验签和核对，不会在失败时自动切换通道重试。网站支付请求指定 `payUrl`，网关也可能以 `payurl` 返回。验签通过后仅接收受信任的 HTTPS 收银台链接。回跳地址为 `/payment/result?payment_no=本站支付流水号`，回跳参数只用于查找本人订单，到账仍须核验网关结果。

1. 从同一个 Jeepay 商户应用取得商户号 `JEEPAY_MCH_NO`、应用 ID `JEEPAY_APP_ID` 和应用签名密钥 `JEEPAY_APP_SECRET`。首次配置时在服务目录执行 `test -e private/jeepay.env || install -m 600 source/deploy/env/jeepay.env.example private/jeepay.env`。按[配置示例](deploy/env/jeepay.env.example)填写，网关地址填 HTTPS 根地址。只允许 common 读取该文件。支付宝和微信的渠道证书由网关管理。
2. 确认 `PAYMENT_PUBLIC_BASE_URL` 指向主站，通知地址为 `https://aigc.redbearai.com/api/orders/payments/notify/jeepay`。保持直连、模拟和沙箱开关关闭。配置齐全并准备联调后再设置 `JEEPAY_ENABLED=true`，运行 `docker compose up -d --no-deps --force-recreate common`。主站和画布需要使用 `VITE_PAYMENTS_ENABLED=true` 重新构建才能显示入口。通过 `GET /api/orders/payments/channels` 核对可用渠道。
3. 按 [Jeepay 接口规则](https://docs.jeequan.com/docs/jeepay/api_rule)和[支付接口](https://docs.jeequan.com/docs/jeepay/payment_api)发送整数分与毫秒时间戳。本站将支付流水号传为 `mchOrderNo`，将 `payOrderId` 记为网关流水号。重复下单使用原幂等键。创建支付超时后，通过原支付流水查单，避免重新支付。网关回调或用户在订单页面主动核实后，仅在签名、商户、应用、币种、金额、支付渠道和订单均匹配且网关状态为 2 时入账。订单、支付与积分流水在同一事务内更新。
4. 首次联调使用已授权的测试订单，分别检查两种扫码方式、重复通知和漏通知查单。以积分流水为到账依据。管理端不通过旧的支付宝或微信直连渠道对 Jeepay 交易补单、退款。涉及退款时需核对网关和本站两侧流水。
5. 暂停入口时先发布 `VITE_PAYMENTS_ENABLED=false` 的前端，核清在途订单后再关闭后端开关并重建 common。关闭后端会停用回调和主动查单。版本回退须保留持久卷、环境配置、历史支付单与积分流水。此次升级复用现有 v2 数据表。

## RedBear Hub 模型服务

- 使用测试密钥前，在 `private/app.env` 设定 `APP_GENERATION_TEST_USER_ID` 为唯一获准测试的普通用户数字 ID，重建 common 与 worker，验证其他账号无法报价后再启用密钥。此项为空或格式错误会拒绝所有生成，未设置时不限制账号。测试结束后先移除 AIEND 密钥并将积分表设为 `{}`，再重建 AIEND。
- 公共后端、画布、管理端、后台任务和 AIEND 统一设置 `APP_MODEL_PROVIDER=redbearhub`。应用只向选定网关派发，不做跨供应商重试。新站点不需要原先的独立开发者控制台，保持 `VITE_HISPEED_ENABLED=false`。
- 在服务器的 `private/aiend.env` 保留生成的内部鉴权，填写 `REDBEARHUB_BASE_URL=https://www.aicrb.com/v1` 和 `REDBEARHUB_API_KEY`。令牌只供 AIEND 使用。模型目录与聊天走 `/v1/models` 和 `/v1/chat/completions`，原生媒体路径从同一域名根路径拼接。切换域名时为新网关单独签发令牌。
- 既有站点在 `private/app.env` 和 `private/aiend.env` 同步设置 `REDBEARHUB_VIDEO_PRICING=terminal_v1`，新站点配置生成器已设置。切换或回退前先等在途任务完成，保留原配置备份，同步重建 common、manage、worker、beat、canvas 和 aiend。旧任务沿用已保存的报价快照。回退应用版本时一并恢复两份配置，不回滚用户余额或删除任务。
- `REDBEARHUB_MODEL_POINTS_JSON` 只为非视频型号配置单次基础积分，例如 `qwen3.6-flash`。启用视频终端价后，未列入价格表的变体不得使用旧的每次调用价格。在旧版未启用视频计费时，该配置包含所有按次计费型号。
- 重建 `aiend` 容器，管理端在「AI 中心 → 模型管理」同步 RedBear Hub 模型。接口为 `POST /api/admin/aiproviders/redbearhub/sync`，后台任务每 5 分钟同步一次。保留启停与可见性设置。已配置令牌时只收录本站有对应请求适配器且授权目录包含的模型。鉴权被拒时清空可用目录，网络异常时保留上次成功的目录。未配置令牌时可离线浏览适配清单。
- 对话支持 Qwen 3.6 Flash。媒体适配包含可灵图片和视频、HappyHorse、HappyWan、MAGI-2、Seedance。各网关实际开放的路由可能不同，目录可见性无法保证所有原生路径可用。视频和图片提交后按原任务号查询，不重新发起结果不明的计费请求。引用素材和生成结果持久化需先配置私有存储。
- 公网前逐一验证计划启用的模型，先从一条低用量任务检查授权、计费、媒体存储及展示。测试令牌不要用于开放访问。替换令牌前等待已受理任务结束。

### 视频计费与对账

公开目录 `/models`、管理端模型定价、画布报价和提交校验共用 [视频终端单价](applications/shared/redbearhub_video_rates.json)。数据取自确认表的「渠道稳定分辨率定价」平台价 I 列和「视频素材加价」平台价 H 列，按原始值保留小数。同型号、场景和分辨率的渠道同价时合并。共 14 个型号、38 个分辨率档位、90 个基础单价和 6 个输入视频单价。未提供渠道成本时保留空值。终端价不再叠加渠道折扣、利润率或后台倍率。

- 站内 1 元 = 100 积分。每个任务先合计人民币费用，最后一次向上取整到整数积分。只由本站冻结和结算，失败按原流水返还。支付关闭时不调用下单接口。
- 8 个按秒型号根据成片秒数计费。MAGI-2 使用请求秒数。HappyWan 和 HappyWan Prime 另外按参考视频总秒数乘输入费率，图像和音频不加价。优先使用回执中各自的输入和输出秒数，避免把两者之和当成输出。指定时长缺回执时使用明确请求值和服务端素材时长。智能时长按模型上限预留，缺少实际输出时长则保留原任务核对。
- 6 个 Seedance 型号按对应场景单价乘实际计费 Token 数再除以 1,000,000。视频输入优先匹配视频生视频单价，不加收每秒素材费。预冻结按文档分辨率、宽高比和每秒 24 帧估算，另计首帧，每帧估算量为像素数除以 1024，自适应比例取该档最大像素数，输入视频按素材与输出两者较长时长估算额外用量。结算只读原任务的 `usage.completion_tokens`，无此字段时读 `usage.total_tokens`。缺失用量时只查询原任务，不重复下单或用时长替代 Token 结算。
- 任务快照 `redbearhub_request.video_meter` 保存当次费率、分辨率、场景和预留金额，`settlement_result.video_bill` 保存实际用量和费用明细。延续本站结算上限，差额退回，超出冻结额的部分记录在快照中，不追加扣款。对账时用服务商任务号对应聚合平台流水，区分终端价、实际扣分和供应商成本。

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
