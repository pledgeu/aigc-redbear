# HiSpeed 独立模型平台

本目录是可选的独立模型平台。请使用独立的数据库、密钥、存储与域名。

## 启动

### 本机运行（已提供 macOS / Linux 启动器）

安装 Python 3.12、Node 24、PostgreSQL 16+、Redis 和 FFmpeg，然后在本目录执行：

```sh
python3.12 scripts/hispeed.py configure
python3.12 scripts/hispeed.py install
python3.12 scripts/hispeed.py up
```

首次配置会在 `.env` 生成独立密码；`configure` 遇到已有文件不会覆盖。安装只需要做一次，启动器自动使用本目录 `.venv`。Node 不在 PATH 时设置 `HISPEED_NODE`，PostgreSQL 工具不在 PATH 时设置 `HISPEED_PG_BINDIR`，二者应指向本机安装位置，无需修改代码。

- 控制台：<http://hispeed.localhost:18573/hispeed/dashboard>
- 管理端：<http://hispeed.localhost:18577/ai/open-platform>
- API：`http://hispeed.localhost:18573/api/open/v1`
- 登录账号与密码：本目录 `.env` 中的 `HISPEED_ADMIN_ACCOUNT`、`HISPEED_ADMIN_PASSWORD`。

`.localhost` 由现代浏览器解析到本机，用于隔离其他 localhost 应用的同名登录 Cookie。只读脚本验证可使用 `127.0.0.1`；两个浏览器入口请使用同一个主机名。管理端未登录时跳转到本包登录页。

```sh
python3.12 scripts/hispeed.py status
python3.12 scripts/hispeed.py down
```

`down` 保留数据库与媒体文件。重复 `up` 不重复建表、不重置管理员密码、不重置余额。端口占用会明确失败，不停止其他程序。日志在 `.runtime/logs/`；数据库、Redis 持久化数据和私有媒体均在 `.runtime/`。

### Docker Compose

不需要本机安装 Node、Python 包或数据库；需要 Docker Engine / Docker Desktop 及 Compose：

```sh
python3 scripts/hispeed.py configure
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 backend worker aiend
# 停止并保留数据
docker compose down
```

两个网页端口同上。PostgreSQL、Redis、后端和 AI 内部端口不发布到宿主机；数据库、Redis 和媒体使用独立命名卷。第一次启动执行 `bootstrap`，之后幂等检查版本。不要对已有 其他站点的数据库运行 bootstrap，它会拒绝非空的未知数据库。

本机启动器与 Compose 使用不同的数据目录/卷，不能同时占用相同网页端口。此交付的 Compose 默认是本机 HTTP 独立环境；公网部署需设置真实域名、HTTPS、精确 CORS、`COOKIE_SECURE=true`、生产支付和 OSS 配置，以及相应的 `APP_ENV`。生产环境不启用本地媒体适配器。

## 首次使用

1. 登录控制台，默认应用已经创建。先在管理端“积分管理”给独立账号分配积分，或配置自己的支付渠道。新实例默认余额为 0；不复制原项目的真实余额。
2. “HiSpeed 模型接入”维护供应商、模型发布、版本和单模型定价。首次安装从空目录开始，需要在此页面接入供应商。纯源码首次初始化的积分单价和美元换算参数是初始配置，使用美元计价模型前请在管理端核对；可在初始化前设置 `HISPEED_POINT_VALUE_CNY` 与 `HISPEED_USD_CNY_RATE`。
3. 控制台创建 API Key，可选累计金额上限；复制一次性 Key 后使用本实例的 `/api/open/v1` 地址调用。原 API 路径、任务编号结构、前端偏好 storage key 保持一致。
4. 本机生成输出与应用上传文件使用 `.runtime/media/`，通过带应用归属校验的 API 读取。在线体验在本地存储模式自动使用 multipart 上传，再由后端将参考素材传给已发布的 HiSpeed 供应商模型；云存储模式支持 OSS 直传，广州网页使用同源 multipart 上传。图生图、图生视频的输入素材可在表单和历史详情预览，生成结果同时提供给 API 用户和控制台。真实第三方可用性取决于相应账号、网络和余额。

## 包内容

| 路径 | 用途 |
| --- | --- |
| `frontend/` | HiSpeed 控制台、独立登录、充值/流水、会话管理 |
| `admin/` | 模型接入、发布、定价、供应商与账户管理界面 |
| `backend.py` | 独立 API 入口，挂载 HiSpeed、认证、订单、支付通知、积分、优惠券与文件路由 |
| `applications/hidata_backend/hidata_common_backend/` | 业务逻辑、ORM、生成/维护/Webhook 任务与回归测试 |
| `applications/hidata_backend/hidata_manage_backend/` | 管理 API |
| `applications/hidata_aiend/` | 图片、视频、音频供应商适配与内部执行协议 |
| `applications/shared/`、`applications/hidata_backend/shared/` | DNS、日志、认证及供应商协议依赖 |
| `packages/frontend-sdk/`、`sdks/` | 前端共享 SDK 与调用 SDK |
| `database/` | 新库初始化和旧库升级的 SQL 参考 |
| `scripts/`、`deploy/`、`compose.yaml` | 配置、安装、启动、验证、打包与容器配置 |

保留了必要的原 Python `applications.*` 导入命名空间和少量跨域兼容模块；所有实际代码位于本目录，不是指向原仓库的链接。这里的异步执行采用开发源码的 Celery 队列，不能直接覆盖原线上 Redis Streams / outbox 架构。

## 环境与数据

配置优先级：`env/<service>.env.example` → `env/<service>.env` → 根 `.env`。启动器不继承原项目的 `DEV_*` / `PROD_*` 等配置覆盖；Compose 在此基础上把数据库、Redis、内部服务地址改为容器服务名。

- `env/backend.env`、`env/aiend.env`：本机独立服务配置，按需填写第三方凭据。
- `env/source/`：原 `.env` 与原运行环境配置的私有备份，启动器不会加载它们。
- 根 `.env`：新实例的数据库、认证、服务间密钥、端口地址、管理员和白名单。按实例生成供应商加密主密钥。
- `database/catalog.private.json`：供应商、内部模型、连接、公开模型及历史发布版本。**不含用户、登录会话、客户 Key、生成任务或钱包余额。**

真实配置、原配置备份和私有模型快照均已被 `.gitignore` 排除，并采用 0600 文件权限；不能提交至公开仓库。带环境的交付压缩包包含真实凭据，只能私下保存/传输。数据库备份必须连同加密主密钥保管，否则旧连接无法解密。

新部署请使用独立站手册中的生产覆盖配置。HISPEED_CONSOLE_ACCOUNTS=* 允许所有有效用户进入控制台。旧的本地配置若仍是管理员白名单，需改为星号并重启；ADMIN_ALLOWED_ACCOUNTS 仍只填管理员账号。

Git 中提供源码、环境模板和启动脚本；真实 `.env`、`env/*.env`（离线测试配置除外）、原配置备份和私有模型快照只保留在本地及私有交付包。克隆后可只复制 `hispeed/` 到任意目录，再按上面的命令配置、安装与启动。需要恢复随私有包提供的供应商目录时，应同时复制 `env/backend.env`、`env/aiend.env` 和 `database/catalog.private.json`，在首次初始化前执行 `configure`，由它保留匹配的加密主密钥。已有根 `.env` 时不会覆盖主密钥，需自行核对。请勿使用 `git add -f` 提交这些私有文件。

## 验证与打包

```sh
# 无真实供应商请求的 HTTP 登录 / Key / 管理 API 验收
.venv/bin/python scripts/smoke.py
# 本地素材上传、磁盘落地、API/控制台预览和权限检查；无供应商生成费用
.venv/bin/python scripts/verify_input_upload.py
# 离线 Python 回归（先安装 requirements-dev.txt）
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python scripts/test.py
# 两个前端分别在自己的目录执行
cd frontend
npm run build
node --experimental-strip-types --test tests/developer-*.test.mjs
```

管理端构建应另开命令，在 `admin/` 执行 `npm run build`。验证记录见 `VERIFICATION.md`。

```sh
# 生成不含真实配置的源码包
python3 scripts/package.py
# 生成含当前 env 与模型配置的私有可交付包
python3 scripts/package.py --with-env
```

产物放在本目录 `dist/`。压缩包不包含 `.venv`、`node_modules`、数据库运行数据或日志；解压后执行安装与启动命令。

## Seedance 2.5

Seedance 2.5 公开模型 ID 为 `doubao-seedance-2-5-260628`，界面显示 `hispeed/seedance-2.5`。用 HiSpeed 应用 Key 访问 `/api/v3/contents/generations/tasks`，支持创建、查询、列表、取消本地排队和删除终态记录。原 `/api/open/v1/contents/generations/tasks` 保留积分扩展和幂等重放。图片、音频接受公网 URL 或 Base64 Data URL，视频接受公网 URL。三类素材都可通过本应用的 `asset://<file_id>` 引用。逐任务回调使用公网 HTTPS。

下面的示例用同一个请求体传一张参考图、一个音频。将示例地址换成可公开下载的文件地址，设置请求头 `Authorization: Bearer <HiSpeed 用户 API Key>` 和 `Content-Type: application/json`。向 `https://hispeed.example.com/api/v3/contents/generations/tasks` 发送 POST 会创建付费任务。重试时沿用同一 `Idempotency-Key` 和完全相同的请求体。

```json
{
  "model": "doubao-seedance-2-5-260628",
  "content": [
    {"type": "text", "text": "蓝色纸帆船在水面轻轻漂浮，镜头缓慢靠近。"},
    {"type": "image_url", "role": "reference_image", "image_url": {"url": "https://example.com/boat.png"}},
    {"type": "audio_url", "role": "reference_audio", "audio_url": {"url": "https://example.com/tone.wav"}}
  ],
  "omni_reference_task_type": "reference",
  "resolution": "480p",
  "ratio": "16:9",
  "duration": 4,
  "generate_audio": true,
  "return_last_frame": true
}
```

用 Base64 时仅替换两个 `url` 值，分别使用 `data:image/png;base64,<图片编码>` 和 `data:audio/wav;base64,<音频编码>`。视频需用 `type=video_url`、`role=reference_video` 和 `video_url.url`，不接受视频 Base64。创建成功后取响应的 `id`，用同一用户 Key 请求 `GET /api/v3/contents/generations/tasks/{id}`。状态为 `succeeded` 后从 `content.video_url` 下载视频。查看余额扣费可用 `GET /api/open/v1/contents/generations/tasks/{id}` 的 `charged_points`。
