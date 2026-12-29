#!/usr/bin/env python3
"""Write a standalone site to stdout. Never change or reload Nginx."""
import argparse
from pathlib import Path
import re


# Phone login creates a new account when no phone identity exists.
SMS_DISABLED = """
    location = /api/auth/sms/config {
        default_type application/json;
        return 200 '{"code":200,"success":true,"data":{"enabled":false}}';
    }
"""
PRIVATE_PREVIEW = SMS_DISABLED + """
    location ~* ^/(api/((auth|users?)/(phone|sms|credentials|register|sign[-_]?up)|users?/create|register|sign[-_]?up)|hidata_backend_users?/(register|create))(/|$) {
        default_type application/json;
        return 403 '{"code":403,"success":false,"message":"内测期间暂不开放注册或短信登录，请使用已有账号密码登录。"}';
    }
"""


DENY_LEGACY_AUTH = """
    location ~* ^/(api/(auth/(phone|sms|credentials|sign[-_]?up)|users?/(phone|sms|register|sign[-_]?up|create)|register|sign[-_]?up)|hidata_backend_users?/(register|create))(/|$) {
        default_type application/json;
        return 403 '{"code":403,"success":false,"message":"请使用用户名和密码注册或登录。"}';
    }
"""
PASSWORD_ONLY = SMS_DISABLED + DENY_LEGACY_AUTH

# Nginx selects the first matching regex. Forward only the current web flow.
SMS_LOGIN = """
    location ~ ^/api/auth/(sms/(config|challenge|code)|phone/login|credentials)/?$ {
        access_log off;
        add_header Cache-Control "no-store" always;
        client_max_body_size 8k;
        proxy_pass http://127.0.0.1:8001;
    }
""" + DENY_LEGACY_AUTH


def render(*, domain="example.com", www=False, hapi=False, hiadmin=False, acme_only=False, port_prefix=8,
           private_preview=False, password_only=False, sms_login=False, ipv4_only=False, behind_caddy=False, admin_domain=None):
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(domain) > 247 or not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", domain):
        raise ValueError("Use a DNS name such as example.com without a scheme or port.")
    if admin_domain is not None and (len(admin_domain) > 253 or
            not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", admin_domain)
            or admin_domain in {domain, f"www.{domain}", f"api.{domain}"}):
        raise ValueError("Use a distinct DNS name for the admin site.")
    if sum((private_preview, password_only, sms_login)) > 1:
        raise ValueError("private_preview, password_only and sms_login are mutually exclusive")
    if not 1 <= port_prefix <= 65:
        raise ValueError("port prefix must be between 1 and 65")
    template = Path(__file__).with_name("nginx.conf").read_text().replace("example.com", domain)
    if behind_caddy and acme_only:
        raise ValueError("Caddy handles ACME for the loopback deployment")
    if ipv4_only or behind_caddy:
        template = re.sub(r"(?m)^    listen \[::\]:[^;]+;\n", "", template)
    http, tls = template.split("# Web\n")
    web, optional = tls.split("# API\n")
    api, admin = optional.split("# Management\n")
    hosts = [domain]
    if www:
        hosts.append(f"www.{domain}")
    web_hosts = hosts.copy()
    if hapi:
        hosts.append(f"api.{domain}")
    if hiadmin:
        hosts.append(admin_domain or f"admin.{domain}")

    def select_hosts(section, names):
        names_pattern = "|".join(map(re.escape, names))
        section = re.sub(r"server_name [^;]+;", f"server_name {' '.join(names)};", section, count=1)
        return re.sub(r"if \(\$host !~ [^ ]+\)", lambda _: f"if ($host !~ ^({names_pattern})$)", section, count=1)

    config = select_hosts(http, hosts)
    if acme_only:
        return config.replace("return 301 https://$host$request_uri;", "return 404;")
    if sms_login:
        web = web.replace("server {\n", "server {\n" + SMS_LOGIN)
        admin = admin.replace("server {\n", "server {\n" + PASSWORD_ONLY)
        api = api.replace("server {\n", "server {\n" + PASSWORD_ONLY)
    config += "# Web\n" + select_hosts(web, web_hosts)
    if hapi:
        config += "# API\n" + api
    if hiadmin:
        config += "# Management\n" + select_hosts(admin, [hosts[-1]])
    if behind_caddy:
        # Caddy terminates TLS, strips spoofed forwarding headers, and connects via loopback.
        config = config.split("# Web\n", 1)[1]
        config = re.sub(r"(?m)^    ssl_[^;]+;\n", "", config)
        config = config.replace("listen 443 ssl;", "listen 127.0.0.1:28080;")
        config = config.replace("X-Forwarded-Proto $scheme;", "X-Forwarded-Proto https;")
        config = ("set_real_ip_from 127.0.0.1;\nreal_ip_header X-Forwarded-For;\n"
                  "server { listen 127.0.0.1:28080 default_server; return 404; }\n" + config)
    if private_preview or password_only:
        # Insert before other regex locations on every public vhost.
        config = config.replace("server {\n", "server {\n" + (PRIVATE_PREVIEW if private_preview else PASSWORD_ONLY))
    return config.replace("http://127.0.0.1:800", f"http://127.0.0.1:{port_prefix}00")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-domain", help="separate DNS name for the admin site")
    parser.add_argument("--domain", default="example.com", help="site DNS name, without a scheme or port")
    parser.add_argument("--www", action="store_true", help="also serve the www subdomain")
    parser.add_argument("--api", "--hapi", dest="hapi", action="store_true", help="also serve the api subdomain")
    parser.add_argument("--admin", "--hiadmin", dest="hiadmin", action="store_true", help="also serve the admin subdomain")
    parser.add_argument("--acme-only", action="store_true", help="HTTP challenge files only, no TLS or proxy")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--password-only", action="store_true", help="allow account registration without SMS")
    mode.add_argument("--sms-login", action="store_true", help="let only the web host request SMS login from common")
    mode.add_argument("--private-preview", action="store_true", help="deny public sign-up and SMS sign-in")
    parser.add_argument("--ipv4-only", action="store_true", help="omit all IPv6 listen directives")
    parser.add_argument("--behind-caddy", action="store_true", help="listen only on 127.0.0.1:28080 behind HTTPS Caddy")
    parser.add_argument("--port-prefix", type=int, default=8, help="8 for 8001 etc., 28 for 28001 etc.")
    try:
        print(render(**vars(parser.parse_args())), end="")
    except ValueError as exc:
        parser.error(str(exc))
