"""Offline checks for the new-server package. Only synthetic keys enter these tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from dotenv import dotenv_values
from deploy.standalone import prepare


class TestInstallation(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.output = self.root / "private"
        override = patch.object(prepare, "ROOT", self.root)
        override.start()
        self.addCleanup(override.stop)
        (self.root / "env").mkdir()
        (self.root / "database").mkdir()
        self.catalog = self.root / "database/catalog.private.json"
        self.origin = "https://speed.example.test"
        self.key = Fernet.generate_key()
        prepare.write_env(self.root / ".env", {"HIDATA_OPEN_MEDIA_MASTER_KEY": self.key.decode(),
                                               "DATABASE_PASSWORD": "never-copy", "JWT_SECRET": "never-copy"})
        settings = {f"ALIYUN_OSS_{name}": "synthetic" for name in (
            "ACCESS_KEY_ID", "ACCESS_KEY_SECRET", "REGION", "BUCKET", "ENDPOINT", "DOMAIN")}
        settings.update({f"TENCENT_SMS_{name}": "synthetic" for name in (
            "SECRET_ID", "SECRET_KEY", "SDK_APP_ID", "SIGN_NAME", "LOGIN_TEMPLATE_ID", "REGISTER_TEMPLATE_ID")})
        settings.update(ALIPAY_ENABLED="true", WECHAT_PAY_ENABLED="true", ALIPAY_NOTIFY_URL="https://old.invalid/",
                        ALIPAY_PRIVATE_KEY="local\\nfixture", WECHAT_PAY_MCH_PRIVATE_KEY="two\nlines",
                        EMAIL_HOST_PASSWORD="never-copy", JWT_SECRET="never-copy",
                        ALIYUN_OSS_DOMAIN="https://oss.example.test")
        prepare.write_env(self.root / "env/backend.env", settings)
        prepare.write_env(self.root / "env/aiend.env", {"DREAMKEY_API_KEY": "for-ai-only", "OTHER_KEY": "never-copy",
                          "OSPREY_SEEDANCE_25_API_KEY": "domestic-only", "OSPREY_API_KEY": "never-copy"})
        self.catalog.write_text(json.dumps({
            "open_model_publications": [{"enabled": True}],
            "open_media_connections": [{"encrypted_key": Fernet(self.key).encrypt(b"provider-secret").decode()}],
        }))

    def test_installation_has_independent_keys_and_scoped_credentials(self):
        prepare.init_private(self.output, self.origin)
        def role(name):
            path = self.output / f"{name}.env"
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("never-copy", path.read_text())
            return dotenv_values(path)

        api, admin, worker, ai = map(role, ["backend", "admin", "worker", "aiend"])
        self.assertEqual(ai["OSPREY_SEEDANCE_25_API_KEY"], "domestic-only")
        self.assertEqual(ai["HISPEED_SEEDANCE_PRIMARY"], "osprey")
        for restricted in (api, admin, worker, role("bootstrap")):
            self.assertNotIn("OSPREY_SEEDANCE_25_API_KEY", restricted)
        self.assertEqual(api["HISPEED_CONSOLE_ACCOUNTS"], "*")
        self.assertEqual(api["ADMIN_ALLOWED_ACCOUNTS"], role("bootstrap")["HISPEED_ADMIN_ACCOUNT"])
        self.assertEqual(api["DATABASE_PASSWORD"], role("compose")["DATABASE_PASSWORD"])
        self.assertEqual(api["HISPEED_COOKIE_PREFIX"], "hispeed_")
        self.assertEqual(api["COOKIE_DOMAIN"], "")
        self.assertEqual(api["ALIYUN_OSS_DOMAIN"], "https://oss.example.test/hispeed")
        for conf in (api, admin, worker, ai):
            self.assertNotIn("HISPEED_ADMIN_PASSWORD", conf)
            self.assertEqual(conf["AIEND_INTERNAL_SERVICE_SECRET"], api["AIEND_INTERNAL_SERVICE_SECRET"])
        self.assertNotIn("DATABASE_PASSWORD", ai)
        self.assertNotIn("TENCENT_SMS_SECRET_KEY", admin)
        self.assertNotIn("ALIPAY_PRIVATE_KEY", worker)
        self.assertNotIn("ALIPAY_PRIVATE_KEY", ai)
        self.assertEqual(admin["ALIPAY_NOTIFY_URL"], self.origin + "/api/orders/payments/notify/alipay")
        self.assertEqual(admin["WECHAT_PAY_MCH_PRIVATE_KEY"], "two\nlines")
        self.assertNotEqual(ai["HIDATA_OPEN_MEDIA_MASTER_KEY"], self.key.decode())
        catalog = prepare.read_catalog(self.output / "database/catalog.private.json")
        decoded = Fernet(ai["HIDATA_OPEN_MEDIA_MASTER_KEY"]).decrypt(catalog["open_media_connections"][0]["encrypted_key"])
        self.assertEqual(decoded, b"provider-secret")
        with self.assertRaises(FileExistsError):
            prepare.init_private(self.output, self.origin)

    def test_mail_credentials_only_in_login_api(self):
        path = self.root / "env/backend.env"
        source = dict(dotenv_values(path))
        source.update(HISPEED_EMAIL_AUTH_ENABLED="true", HISPEED_EMAIL_CODE_HASH_SECRET="never-copy",
                      EMAIL_HOST="smtp.example.test", EMAIL_PORT="465", EMAIL_HOST_USER="sender",
                      EMAIL_HOST_PASSWORD="only-for-smtp", EMAIL_USE_SSL="true", EMAIL_USE_TLS="false",
                      DEFAULT_FROM_EMAIL="sender@example.test")
        path.unlink()
        prepare.write_env(path, source)
        prepare.init_private(self.output, self.origin)
        api = dotenv_values(self.output / "backend.env")
        self.assertEqual(api["EMAIL_HOST_PASSWORD"], "only-for-smtp")
        self.assertEqual(api["HISPEED_EMAIL_AUTH_ENABLED"], "true")
        self.assertGreaterEqual(len(api["HISPEED_EMAIL_CODE_HASH_SECRET"]), 32)
        for name in ("admin", "worker", "aiend", "bootstrap", "compose"):
            config = dotenv_values(self.output / f"{name}.env")
            self.assertFalse(any(k.startswith(("EMAIL_", "HISPEED_EMAIL_")) for k in config))
            self.assertNotIn("DEFAULT_FROM_EMAIL", config)
        for invalid in ({"EMAIL_HOST_USER": ""}, {"EMAIL_USE_TLS": "true"}, {"EMAIL_USE_SSL": "false"},
                        {"HISPEED_EMAIL_DAILY_LIMIT": "0"}, {"EMAIL_PORT": "65536"}):
            with self.assertRaises(ValueError):
                prepare.configure_email({}, {**source, **invalid})

    def test_unknown_snapshots_rejected(self):
        for data in ({"users": []}, {"open_api_keys": []}, {"user_point_accounts": []},
                     {"system_configs": [{"config_key": "hispeed.tier.user.1"}]}):
            self.catalog.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                prepare.read_catalog(self.catalog)

    def test_movable_https_site(self):
        for folder, source in (("frontend", "/assets/"), ("admin", "/admin/assets/")):
            root = self.root / folder / "dist"
            (root / "assets").mkdir(parents=True)
            (root / "index.html").write_text(source + "test.js")
            (root / "assets/test.js").write_text("hispeed_")
        out = self.root / "web-release"
        prepare.release(out, "speed.example.test", "new-site")
        site = (out / "closed.conf").read_text()
        self.assertIn("server_name speed.example.test", site)
        self.assertNotIn("hidata.art", site)
        self.assertNotIn("hispeedai.cn", site)
        self.assertNotIn("proxy_pass https", (out / "app.inc").read_text())
        self.assertIn("listen 127.0.0.1:19443", (out / "preview.conf").read_text())
        self.assertNotIn("listen 443 ssl", (out / "preview.conf").read_text())
