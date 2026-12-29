# example.com 单机网关

以 Ubuntu 24.04 和 Nginx 1.24 为例。每个服务只监听本地回环，公网请求由 Nginx 处理。主域与 www 可直接提供同一份页面，无主域到 www 的强制跳转。

## 从仓库根目录生成单站文件

`render.py` 只向标准输出写入配置，不连接服务器或修改系统。通过 `--domain` 指定根域名，下面的 `example.com` 需替换为实际域名。可按实际 DNS 追加 `--www`、`--api`、`--admin`。下列命令使用端口前缀 28，避免占用本机已有的 8000 和 8002。

```sh
python3 deploy/nginx/render.py --domain example.com --acme-only --port-prefix 28 > /tmp/app-acme.conf
python3 deploy/nginx/render.py --domain example.com --port-prefix 28 > /tmp/app-https.conf
```

例如四个域名都已解析并包含在证书中时，可生成完整站点。

```sh
python3 deploy/nginx/render.py --domain example.com --port-prefix 28 --www --api --admin > /tmp/app-https.conf
```

`nginx.conf` 是生成器使用的完整模板，启用全部域名且默认端口前缀为 8。现有服务器使用前缀 28 时部署生成后的文件。只启用一份本站配置。

## 账号密码模式与 IPv4 监听

主站需要短信登录时使用 `--sms-login`。该选项仅允许主站将短信配置、验证题、验证码、手机号登录和初设密码请求转给公共后端。管理端和独立 API 域名均保持密码模式。启用、检查和回退步骤见[主站短信登录](../../DEPLOYMENT.md#主站短信登录)。

现有 Nginx 仅监听 IPv4 时，验证文件和 HTTPS 文件都加 `--ipv4-only`，避免额外创建 IPv6 监听。主域、www 和管理域名均已解析的账号密码配置可使用下列命令。

```sh
python3 deploy/nginx/render.py --domain example.com --www --admin --port-prefix 28 --password-only --ipv4-only --acme-only > /tmp/app-acme.conf
python3 deploy/nginx/render.py --domain example.com --www --admin --port-prefix 28 --password-only --ipv4-only > /tmp/app-https.conf
```

`--password-only` 允许公开的 `/api/auth/register` 和密码登录，在本站所有域名拒绝短信、手机登录和旧开户接口。短信配置返回 `enabled=false`，后端保持 `SMS_AUTH_ENABLED=false`。需要暂时关闭公众注册时改用 `--private-preview`，主站同步设置 `VITE_PRIVATE_PREVIEW=true`。两种模式均允许后台管理员创建用户。代理覆盖外部的 X-Forwarded-For，应用只信任应用网桥网关，配置见[部署说明](../../DEPLOYMENT.md)。

## 接入现有 Nginx

1. 先用 `sudo nginx -T` 检查现有站点、端口和证书路径。确认没有同名虚拟主机，且 `http` 上下文已包含 `/etc/nginx/sites-enabled/*`。仅管理 `/etc/nginx/sites-enabled/zz-example.com` 这一项。保留其他站点、默认站点以及原有全局配置。
2. 首次申请证书前准备 `/var/www/app-acme/.well-known/acme-challenge/`，将上面生成的 HTTP 验证文件作为本站配置。它仅监听 HTTP 并提供验证文件，其他路径均返回 404。若目标文件已存在，先确认归属并备份到 `sites-enabled` 以外的位置。
3. 每次替换本站文件后执行 `sudo nginx -t`。通过并核对站点无冲突后，再执行 `sudo systemctl reload nginx`。重载会读取所有启用的配置，请先确认没有其他待发布的变更。若验证失败，立即恢复该站点的备份，首次安装则移除新建的本站文件。
4. 按[证书说明](../certificates/README.md)签发证书。确认 `/etc/letsencrypt/live/example.com/fullchain.pem` 和 `privkey.pem` 就绪，切换到 HTTPS 配置并重复验证。HTTP 验证与 HTTPS 两份配置须使用相同子域选项。
5. 复核原有域名以及未知 Host 的默认站点响应，确认 `/canvas`、`/canvas/new`、`/home` 和各自静态资源能访问。主域与 API 域的 `/api/admin/`、`/api/showcase/admin/` 和内部接口均应返回 404。

## 端口

| 服务 | 前缀 28 | 默认前缀 8 | 用途 |
| --- | --- | --- | --- |
| AIEND | 28000 | 8000 | 仅内部应用访问 |
| 公共后端 | 28001 | 8001 | 登录、上传、计费、生成、支付回调及其他公共 API |
| 画布后端 | 28002 | 8002 | `/api/canvas` 及其子路径 |
| 管理后端 | 28005 | 8005 | 仅 `admin.example.com/api/admin/` |

`api.example.com` 可选，提供同样的业务 API 分流。管理端的会话和作品审核接口由公共后端提供。服务环境变量见[后端示例](../env/README.md)。

## 静态资源

使用 Node 24，在对应应用目录分别执行构建。生产构建不要带入本机开发端口。主站指定 `VITE_CANVAS_APP_URL=https://example.com`，画布指定 `VITE_COMMON_APP_URL=https://example.com`。启用独立管理域名时，主站构建设置 `VITE_ADMIN_APP_URL=https://admin.example.com`，管理端构建设置 `VITE_MAIN_APP_ORIGIN=https://example.com`。跨子域共享语言设置时，三个前端都指定 `VITE_LOCALE_COOKIE_DOMAIN=example.com`。

| 前端 | 构建命令 | 将 dist 内的内容放到 |
| --- | --- | --- |
| 主站 common | `npm run build` | `/srv/app/www/` |
| 画布 canvas | `npm run build -- --base /canvas/` | `/srv/app/www/canvas/` |
| 管理 manage | `npm run build` | `/srv/app/admin/` |

主站与画布共用一个站点目录。先放置主站，再加入画布，避免主站同步时清空子目录。管理前端单独存放，确保主站无法通过静态路径读取。每份构建都要保留自己的 `index.html` 和 `assets/`。

`/materials/{pre,team}/` 和 `/materials/processes/` 由主站同源提供。画布的 `/canvas/materials/` 请求也读取此目录。素材缺失返回 404。若索引引用了未随包提供的文件，部署方应将已授权的素材放在索引指定的 `previews/`、`originals/` 路径。用户上传及生成文件另行配置自有存储。
