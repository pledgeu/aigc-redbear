"""Offline checks for the single-host application virtual host generator."""
from pathlib import Path
import importlib.util
import itertools
import re
import unittest

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("app_nginx", HERE / "render.py")
gateway = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gateway)


class SiteConfigTests(unittest.TestCase):
    def test_sms_login_passes_only_the_web_flow_and_keeps_admin_separate(self):
        config = gateway.render(hiadmin=True, hapi=True, sms_login=True, behind_caddy=True, port_prefix=28)
        web, other = config.split("# API")
        self.assertNotIn('"enabled":false', web)
        self.assertIn('add_header Cache-Control "no-store" always;', web)
        self.assertEqual(other.count('"enabled":false'), 2)
        self.assertNotIn('sms/(config|challenge|code)', other)
        route = re.search(r"location ~ (\^/api/auth/[^ ]+) \{([^}]+)\}", web)
        self.assertIn("proxy_pass http://127.0.0.1:28001;", route[2])
        self.assertLess(route.start(), web.index("location ~*"))
        for name in ("sms/config", "sms/challenge", "sms/code", "phone/login", "credentials"):
            self.assertRegex("/api/auth/" + name, route[1])
        denied = re.search(r"location ~\* (\^/[^ ]+)", web)[1]
        for name in ("api/auth/phone/register", "api/auth/sms/other", "api/users/create"):
            self.assertNotRegex("/" + name, route[1])
            self.assertRegex("/" + name, denied)
        with self.assertRaises(ValueError):
            gateway.render(password_only=True, sms_login=True)

    def test_caddy_only_accepts_loopback_and_preserves_admin_boundary(self):
        config = gateway.render(domain="demo.example.com", hiadmin=True, behind_caddy=True,
                                port_prefix=28, password_only=True)
        self.assertEqual(re.findall(r"listen ([^;]+);", config),
                         ["127.0.0.1:28080 default_server", "127.0.0.1:28080", "127.0.0.1:28080"])
        self.assertNotRegex(config, "ssl_certificate|acme-challenge|listen 80;")
        self.assertIn("set_real_ip_from 127.0.0.1;", config)
        self.assertIn("proxy_set_header X-Forwarded-Proto https;", config)
        public, admin = config.split("# Management")
        self.assertNotIn("127.0.0.1:28005", public)
        self.assertIn("127.0.0.1:28005", admin)
        self.assertIn("server_name admin.demo.example.com;", admin)

    def test_sibling_admin_and_private_media(self):
        config = gateway.render(domain="demo.example.com", hiadmin=True, admin_domain="admin-demo.example.com",
                                port_prefix=28, behind_caddy=True)
        self.assertNotIn("admin.demo.example.com", config)
        self.assertIn("server_name admin-demo.example.com;", config)
        self.assertIn("location ^~ /api/upload/provider-input/ {\n        access_log off;", config)
        for value in ("demo.example.com", "api.demo.example.com", "x.com;evil", "admin.test:123"):
            with self.assertRaises(ValueError):
                gateway.render(domain="demo.example.com", hiadmin=True, admin_domain=value)

    def test_full_site_matches_template(self):
        self.assertEqual(
            gateway.render(www=True, hapi=True, hiadmin=True),
            (HERE / "nginx.conf").read_text(),
        )

    def test_only_requested_hosts_are_enabled(self):
        for flags in itertools.product([False, True], repeat=3):
            options = dict(zip(("www", "hapi", "hiadmin"), flags))
            expected = {"example.com"} | {
                f"{host}.example.com" for host, enabled in zip(("www", "api", "admin"), flags) if enabled
            }
            for acme in (False, True):
                with self.subTest(**options, acme=acme):
                    config = gateway.render(**options, acme_only=acme, port_prefix=28)
                    names = re.findall(r"server_name ([^;]+);", config)
                    self.assertEqual(set(names[0].split()), expected)
                    self.assertNotIn("default_server", config)
                    self.assertIn("root /var/www/app-acme;", config)
                    if acme:
                        self.assertEqual(len(names), 1)
                        self.assertNotRegex(config, "443|ssl_certificate|proxy_pass|https://")
                        self.assertIn("location / { return 404; }", config)
                    else:
                        self.assertEqual({host for line in names[1:] for host in line.split()}, expected)
                        ports = set(re.findall(r"proxy_pass http://127\.0\.0\.1:(\d+);", config))
                        self.assertEqual(ports, {"28001", "28002"} |
                                         ({"28005"} if options["hiadmin"] else set()))
                        self.assertNotIn("https://www.example.com", config)

    def test_private_preview_blocks_public_signups_only(self):
        config = gateway.render(www=True, hiadmin=True, hapi=True, private_preview=True,
                                ipv4_only=True, port_prefix=28)
        self.assertNotIn("[::]", config)
        self.assertEqual(config.count("location = /api/auth/sms/config"), 4)
        self.assertEqual(config.count('"enabled":false'), 4)
        denied = re.findall(r"location ~\* (\^/[^ ]+) \{\n +default_type application/json;", config)
        self.assertEqual(len(denied), 4)
        for pattern in denied:
            for path in ("/api/auth/register", "/api/auth/register/", "/api/auth/phone/login",
                         "/api/auth/sms/code", "/api/auth/sms/challenge", "/api/user/register",
                         "/api/users/register", "/hidata_backend_users/register"):
                self.assertRegex(path, pattern)
            for path in ("/api/auth/login", "/api/auth/refresh", "/api/auth/sessions",
                         "/api/auth/me", "/api/auth/logout", "/api/admin/users/invite"):
                self.assertNotRegex(path, pattern)
        self.assertNotIn("return 403", gateway.render())
        acme = gateway.render(acme_only=True, ipv4_only=True, private_preview=True)
        self.assertNotIn("[::]", acme)
        self.assertNotIn("/api/", acme)

    def test_password_only_allows_account_signup_and_denies_phone_and_legacy_routes(self):
        config = gateway.render(www=True, hiadmin=True, hapi=True, password_only=True, port_prefix=28)
        self.assertEqual(config.count('"enabled":false'), 4)
        denied = re.findall(r"location ~\* (\^/[^ ]+) \{\n +default_type application/json;", config)
        self.assertEqual(len(denied), 4)
        for pattern in denied:
            for path in ("/api/auth/phone/login", "/api/auth/sms/code", "/api/auth/sms/challenge",
                         "/api/user/register", "/api/users/create", "/hidata_backend_users/register"):
                self.assertRegex(path, pattern)
            for path in ("/api/auth/register", "/api/auth/login", "/api/admin/users/invite"):
                self.assertNotRegex(path, pattern)
        self.assertNotIn("$proxy_add_x_forwarded_for", config)
        self.assertEqual(config.count("proxy_set_header X-Forwarded-For $remote_addr;"), 3)
        with self.assertRaises(ValueError):
            gateway.render(password_only=True, private_preview=True)

    def test_custom_domain_reaches_names_tls_and_host_guards(self):
        config = gateway.render(domain="demo.example.org", hiadmin=True, hapi=True)
        self.assertIn("server_name admin.demo.example.org;", config)
        self.assertIn("/etc/letsencrypt/live/demo.example.org/fullchain.pem", config)
        self.assertIn(r"if ($host !~ ^(demo\.example\.org|api\.demo\.example\.org|admin\.demo\.example\.org)$)", config)
        self.assertNotIn("example.com", config)
        self.assertNotIn(r"example\.com", config)
        with self.assertRaises(ValueError):
            gateway.render(domain="example.org; return 200")

    def test_invalid_prefixes_are_rejected(self):
        for prefix in (-1, 0, 66):
            with self.assertRaises(ValueError):
                gateway.render(port_prefix=prefix)


if __name__ == "__main__":
    unittest.main()
