"""Generate an isolated first-install configuration and a static dual-SPA release."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import sys

from cryptography.fernet import Fernet
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from scripts.hispeed import fresh_settings, private_write
from scripts.bootstrap import read_catalog


def write_env(path, values):
    def quote(value):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

    private_write(path, "".join(f"{k}={quote(v)}\n" for k, v in sorted(values.items())))
    if dict(dotenv_values(path)) != values:
        raise ValueError(f"Invalid dotenv round-trip: {path.name}")


def init_private(path, origin):
    """Never reuse source user credentials, internal secrets, database or Redis addresses."""
    path.mkdir(mode=0o700)
    source = dotenv_values(ROOT / "env/backend.env", interpolate=False)
    original = dotenv_values(ROOT / ".env", interpolate=False)
    settings = fresh_settings()
    settings.update(
        APP_ENV="production", HISPEED_STORAGE="oss", HISPEED_CONTAINER_UID="10001",
        HISPEED_COOKIE_PREFIX="hispeed_", HISPEED_PROXY_IP="172.30.247.1",
        JWT_ISSUER="hispeed", COOKIE_SECURE="true", COOKIE_DOMAIN="",
        AUTH_PUBLIC_BASE_URL=origin, PAYMENT_PUBLIC_BASE_URL=origin, CORS_ALLOWED_ORIGINS=origin,
        HIDATA_COMMON_FRONTEND_SERVICE_URL=origin, HIDATA_MANAGE_FRONTEND_SERVICE_URL=origin + "/admin/",
        HIDATA_MANAGE_BACKEND_SERVICE_URL="http://admin-api:8002", HISPEED_OSS_PREFIX="hispeed",
    )
    # Rewrap connection credentials with new installation keys. Only the selected
    # model configuration is copied. No source JWT, backups or user data are sent.
    catalog = read_catalog(ROOT / "database/catalog.private.json")
    for kind in ("media", "image"):
        key = f"HIDATA_OPEN_{kind.upper()}_MASTER_KEY"
        new = Fernet(settings[key])
        for row in catalog.get(f"open_{kind}_connections", []):
            if not row.get("encrypted_key"):
                raise ValueError("Provide a catalog with encrypted provider credentials")
            row["encrypted_key"] = new.encrypt(Fernet(original[key]).decrypt(row["encrypted_key"])).decode()
    if not any(row["enabled"] for row in catalog["open_model_publications"]):
        raise ValueError("No enabled model")
    private_write(path / "database/catalog.private.json", json.dumps(catalog, ensure_ascii=False))
    write_env(path / "compose.env", {k: settings[k] for k in (
        "DATABASE_USER", "DATABASE_NAME", "DATABASE_PASSWORD", "HISPEED_CONTAINER_UID")})
    provision_ai(path, settings)
    settings.pop("HISPEED_ADMIN_PASSWORD")
    for key in ("ACCESS_KEY_ID", "ACCESS_KEY_SECRET", "REGION", "BUCKET", "ENDPOINT", "DOMAIN"):
        field = "ALIYUN_OSS_" + key
        if not source.get(field):
            raise ValueError(f"Missing {field}")
        settings[field] = source[field]
    settings["ALIYUN_OSS_DOMAIN"] = settings["ALIYUN_OSS_DOMAIN"].rstrip("/") + "/" + settings["HISPEED_OSS_PREFIX"]
    write_env(path / "worker.env", settings)
    configure_checkout(path, settings, source, origin)
    # Payment reconciliation runs in the management API. Verification secrets stay in the login API.
    write_env(path / "admin.env", {k: v for k, v in settings.items()
                                  if not k.startswith(("SMS_", "TENCENT_SMS_", "HISPEED_EMAIL_", "EMAIL_"))
                                  and k != "DEFAULT_FROM_EMAIL"})


def provision_ai(path, settings):
    provider = dotenv_values(ROOT / "env/aiend.env", interpolate=False)
    ai = {k: settings[k] for k in (
        "APP_ENV", "AIEND_INTERNAL_SERVICE_SECRET", "INTEGRATION_MOCK_ENABLED", "HISPEED_STORAGE",
        "HIDATA_OPEN_MEDIA_MASTER_KEY", "HIDATA_OPEN_IMAGE_MASTER_KEY")}
    if provider.get("DREAMKEY_API_KEY"):
        ai.update({k: provider[k] for k in ("DREAMKEY_API_KEY", "DREAMKEY_ENDPOINT", "DREAMKEY_SEEDANCE_25_MODEL")
                   if provider.get(k)})
    if provider.get("OSPREY_SEEDANCE_25_API_KEY"):
        ai["OSPREY_SEEDANCE_25_API_KEY"] = provider["OSPREY_SEEDANCE_25_API_KEY"]
        ai["HISPEED_SEEDANCE_PRIMARY"] = provider.get("HISPEED_SEEDANCE_PRIMARY") or "osprey"
    write_env(path / "aiend.env", ai)
    install = ai.get("DREAMKEY_API_KEY") or (ai.get("OSPREY_SEEDANCE_25_API_KEY") and ai["HISPEED_SEEDANCE_PRIMARY"] == "osprey")
    write_env(path / "bootstrap.env", {**settings,
              "HISPEED_INSTALL_SEEDANCE": "true" if install else "false"})


def configure_email(settings, source):
    """Enable verified signups only when explicitly requested for this site."""
    if (source.get("HISPEED_EMAIL_AUTH_ENABLED") or "").strip().lower() not in {"true", "1", "on", "yes"}:
        return
    for key in ("EMAIL_HOST", "EMAIL_PORT", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "DEFAULT_FROM_EMAIL"):
        if not source.get(key):
            raise ValueError(f"Missing {key}")
    flags = {key: (source.get(key) or "").strip().lower() in {"true", "1", "on", "yes"}
             for key in ("EMAIL_USE_SSL", "EMAIL_USE_TLS")}
    if sum(flags.values()) != 1:
        raise ValueError("Select exactly one SMTP transport: SSL or STARTTLS")
    limit = source.get("HISPEED_EMAIL_DAILY_LIMIT") or "1000"
    if not 0 < int(source["EMAIL_PORT"]) <= 65535 or int(limit) <= 0:
        raise ValueError("Invalid SMTP port or email quota")
    for key in ("EMAIL_HOST", "EMAIL_PORT", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "DEFAULT_FROM_EMAIL"):
        settings[key] = source[key]
    settings.update({key: str(value).lower() for key, value in flags.items()})
    settings.update(HISPEED_EMAIL_AUTH_ENABLED="true", HISPEED_EMAIL_DAILY_LIMIT=limit)
    settings.setdefault("HISPEED_EMAIL_CODE_HASH_SECRET", secrets.token_urlsafe(32))


def configure_checkout(path, settings, source, origin):
    for key, value in source.items():
        if key.startswith(("ALIPAY_", "WECHAT_PAY_", "TENCENT_SMS_")) and value:
            settings[key] = value
    settings.update(
        SMS_AUTH_ENABLED="true", SMS_DAILY_LIMIT=source.get("SMS_DAILY_LIMIT") or "1000",
        ALIPAY_NOTIFY_URL=origin + "/api/orders/payments/notify/alipay",
        ALIPAY_RETURN_URL=origin + "/payment/result",
        WECHAT_PAY_NOTIFY_URL=origin + "/api/orders/payments/notify/wechat_pay",
    )
    for name in ("SECRET_ID", "SECRET_KEY", "SDK_APP_ID", "SIGN_NAME", "LOGIN_TEMPLATE_ID", "REGISTER_TEMPLATE_ID"):
        if not settings.get("TENCENT_SMS_" + name):
            raise ValueError(f"Missing Tencent SMS {name}")
    configure_email(settings, source)
    write_env(path / "backend.env", settings)


def release(out, domain, version):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+\.[a-z]{2,}", domain) or not re.fullmatch(r"[a-z0-9-]+", version):
        raise ValueError("Invalid domain or version")
    out.mkdir(parents=True, exist_ok=False)
    root = f"/opt/hispeed/releases/{version}"
    for src, target in [("frontend", "web"), ("admin", "web/admin")]:
        shutil.copytree(ROOT / src / "dist", out / target)
    if '/admin/assets/' not in (out / "web/admin/index.html").read_text():
        raise ValueError("Build admin with VITE_HISPEED_ADMIN_BASE=/admin/")
    for target in ("web", "web/admin"):
        if not any('hispeed_' in f.read_text() for f in (out / target / "assets").glob("*.js")):
            raise ValueError("Build both sites with VITE_HISPEED_COOKIE_PREFIX=hispeed_")
    app = (DIR / "app.inc").read_text().replace("__ROOT__", root)
    (out / "app.inc").write_text(app)
    site = (DIR / "site.conf").read_text().replace("__DOMAIN__", domain).replace("__ROOT__", root)
    (out / "closed.conf").write_text(site)
    preview = site[:site.index("server {")] + site[site.rindex("server {"):].replace("listen 443 ssl;", "listen 127.0.0.1:19443 ssl;")
    (out / "preview.conf").write_text(preview)
    manifest = (f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out)}\n"
                for p in sorted(out.rglob("*")) if p.is_file())
    (out / "SHA256SUMS").write_text("".join(manifest))


def stack_files(base, version):
    # Ship only these defaults, never mount the workstation's env/ or database/.
    defaults = base / "defaults"
    defaults.mkdir(exist_ok=True)
    for filename in ("backend.env.example", "aiend.env.example"):
        shutil.copyfile(ROOT / "env" / filename, defaults / filename)
    shutil.copyfile(ROOT / "compose.yaml", base / "compose.yaml")
    shutil.copyfile(DIR / "production.yaml", base / "production.yaml")
    (base / "images.env").write_text(
        "HISPEED_PG_IMAGE=hispeed-split:pg-amd64\n"
        "HISPEED_REDIS_IMAGE=hispeed-split:redis-amd64\n"
        f"HISPEED_IMAGE=hispeed-split:{version}\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--init-private", action="store_true")
    args = parser.parse_args()
    base = args.destination.resolve()
    if not base.is_relative_to(ROOT / ".runtime"):
        raise SystemExit("Use a new directory under .runtime/ for release artifacts")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.init_private and (base / "private").exists():
        raise SystemExit("Existing credentials retained. Omit --init-private on upgrades.")
    release(base / args.version, args.domain, args.version)
    stack_files(base, args.version)
    if args.init_private:
        init_private(base / "private", "https://" + args.domain)
