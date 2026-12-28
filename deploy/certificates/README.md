# 站点证书

将命令和 `production.example.json` 中的 `example.com` 替换为网关使用的实际域名。

Ubuntu 24.04 单机沿用已安装的 Nginx 和 Certbot。使用[单站网关生成器](../nginx/README.md)提供验证路径。先确认域名解析到本机、端口 80 可达，证书名称 `example.com` 没有被其他站点使用。

## 首次签发

将 HTTP 验证配置单独安装到 `/etc/nginx/sites-enabled/zz-example.com`，确认 `nginx -t` 成功且现有站点正常后，执行以下命令。

```sh
sudo certbot certonly --webroot -w /var/www/app-acme --cert-name example.com -d example.com
```

使用 `--www`、`--api` 或 `--admin` 时，先检查对应 DNS，再给同一条命令追加相应的 `-d www.example.com`、`-d api.example.com` 或 `-d admin.example.com`。扩展现有证书时保留所有当前需要的名称。成功后确认 `/etc/letsencrypt/live/example.com/` 中的 `fullchain.pem` 和 `privkey.pem` 已就绪，再切换该站点的 HTTPS 配置。私钥留在服务器上。

## 续期

优先复用主机已有的 Certbot 定时器。可用 `sudo certbot renew --cert-name example.com --dry-run` 单独演练本站续期。使用现有部署钩子时，应核对证书更新后会先验证 Nginx 配置再重载。

若主机没有续期机制，可选择本目录的定时器。该方案默认仅处理 `production.example.json` 列出的证书。主机模式直接调用 Certbot、OpenSSL 和 Nginx。服务核对线上和本地证书指纹、主机名、信任链及剩余有效期。需要重载时先执行 `nginx -t`，通过后再执行 `nginx -s reload`。重载会读取主机所有启用的站点，请先核对没有其他待发布的改动。

1. 将脚本和示例配置分别复制到 `/opt/app/ops/tls/renew.py` 与 `/opt/app/ops/tls/config.json`。若使用额外子域，将其加至同一证书名称下的列表。配置无需密钥。
2. 将 `app-tls-renew.service` 和 `app-tls-renew.timer` 安装到 `/etc/systemd/system/`。先检查同名文件并备份，验证单元文件后再加载。
3. 首次手动执行服务并核对结果，通过后再启用定时器。不要重复启动两套续期任务。

```sh
sudo systemd-analyze verify /etc/systemd/system/app-tls-renew.service /etc/systemd/system/app-tls-renew.timer
sudo systemctl daemon-reload
sudo systemctl start app-tls-renew.service
sudo journalctl -u app-tls-renew.service -n 20 --no-pager
sudo systemctl enable --now app-tls-renew.timer
```

定时器每小时触发，随机延迟最多十分钟。部署工具若持有同一把锁 `/opt/app/deploy.lock`，本次检查会跳过。完整诊断保存在私有日志中。回退时仅停用本站定时器，保留现有有效证书。

本地回归可从仓库根目录运行 `.dev/venv/bin/python -m unittest discover -s deploy/certificates -p 'test_*.py' -v`，使用临时证书、本机握手和模拟命令。
