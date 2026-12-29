"""Generate isolated first-run credentials on the target host. Never overwrite an installation."""
import argparse
import os
from pathlib import Path
import re
import secrets


def generate(template: Path, output: Path, domain: str = "example.com", admin_domain=None):
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(domain) > 247 or not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", domain):
        raise SystemExit("Use a DNS name such as example.com without a scheme or port.")
    if admin_domain is not None and (len(admin_domain) > 253 or
            not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", admin_domain)
            or admin_domain in {domain, f"www.{domain}", f"api.{domain}"}):
        raise SystemExit("Use a distinct DNS name for the admin site.")
    os.umask(0o077)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if output.stat().st_mode & 0o077:
        raise SystemExit("Private directory must be accessible only by its owner")
    names = ["postgres", "redis", "app", "aiend", "bootstrap"]
    if any((output / f"{name}.env").exists() for name in names):
        raise SystemExit("Existing credentials found. Keep the original environment files.")

    def write(name, values):
        with (output / f"{name}.env").open("x", encoding="utf8") as target:
            for key, value in values.items():
                print(f"{key}={value}", file=target)

    env = {}
    for line in template.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key] = value
    db, redis = secrets.token_hex(32), secrets.token_hex(32)
    write("postgres", {"POSTGRES_PASSWORD": secrets.token_hex(32), "APP_DB_PASSWORD": db})
    write("redis", {"REDIS_PASSWORD": redis})
    public_url = f"https://{domain}"
    admin_url = f"https://{admin_domain}" if admin_domain else f"https://admin.{domain}"
    origins = f"{public_url},https://www.{domain},{admin_url}"
    env.update(
        APP_ENV="production", APP_MODEL_PROVIDER="redbearhub", PYTHON_DOTENV_DISABLED="1",
        REDBEARHUB_VIDEO_PRICING="terminal_v1",
        DATABASE_HOST="postgres", DATABASE_PORT="5432", DATABASE_NAME="app",
        DATABASE_USER="app", DATABASE_PASSWORD=db,
        REDIS_HOST="redis", REDIS_PORT="6379", REDIS_PASSWORD=redis,
        CELERY_BROKER_URL=f"redis://:{redis}@redis:6379/1",
        HIDATA_COMMON_BACKEND_URL="http://common:8001",
        HIDATA_COMMON_BACKEND_SERVICE_URL="http://common:8001",
        HIDATA_AIEND_SERVICE_URL="http://aiend:8000",
        HIDATA_CANVAS_BACKEND_SERVICE_URL="http://canvas:8002",
        HIDATA_MANAGE_BACKEND_SERVICE_URL="http://manage:8005",
        HIDATA_COMMON_FRONTEND_SERVICE_URL=public_url,
        HIDATA_CANVAS_FRONTEND_SERVICE_URL=f"{public_url}/canvas",
        HIDATA_MANAGE_FRONTEND_SERVICE_URL=admin_url,
        AUTH_PUBLIC_BASE_URL=public_url,
        PAYMENT_PUBLIC_BASE_URL=public_url,
        JWT_JWKS_URL="http://common:8001/.well-known/jwks.json",
        # The application bootstrap creates the showcase tables before starting the API.
        SHOWCASE_ENABLED="true",
        CANVAS_AIEND_DIRECT_TEXT_ENABLED="false",
        CORS_ALLOWED_ORIGINS=origins, ADMIN_CORS_ALLOWED_ORIGINS=origins,
        AUTH_SESSIONS_ENABLED="true", COOKIE_DOMAIN="" if admin_domain else f".{domain}",
        COOKIE_SECURE="true", JWT_ISSUER="app", JWT_KEY_ID="app-1",
        ADMIN_ALLOWED_ACCOUNTS="app_admin", PAYMENT_GATEWAY_REQUIRED="false",
        ALIPAY_ENABLED="false", WECHAT_PAY_ENABLED="false", SMS_AUTH_ENABLED="false",
        PAYMENT_MOCK_ENABLED="false", PAYMENT_SANDBOX_ENABLED="false",
    )
    for key in ("JWT_SECRET", "INTERNAL_SERVICE_SECRET", "AUTH_SESSION_HASH_SECRET",
                "GENERATION_QUOTE_SECRET", "AIEND_INTERNAL_SERVICE_SECRET", "SMS_CODE_HASH_SECRET"):
        env[key] = secrets.token_hex(48)
    env.pop("HISPEED_API_KEY", None)
    write("app", env)
    # Keep the upstream credential out of the shared backend environment.
    aiend = {key: env[key] for key in (
        "APP_ENV", "APP_MODEL_PROVIDER", "PYTHON_DOTENV_DISABLED", "AIEND_INTERNAL_SERVICE_SECRET",
        "INTEGRATION_MOCK_ENABLED", "HIDATA_COMMON_BACKEND_SERVICE_URL", "REDBEARHUB_VIDEO_PRICING",
    )}
    write("aiend", {**aiend, "REDBEARHUB_BASE_URL": "https://www.aicrb.com/v1",
                    "REDBEARHUB_API_KEY": "", "REDBEARHUB_MODEL_POINTS_JSON": "{}"})
    write("bootstrap", {"APP_ADMIN_ACCOUNT": env["ADMIN_ALLOWED_ACCOUNTS"],
                        "APP_ADMIN_PASSWORD": secrets.token_urlsafe(24)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--admin-domain", help="separate DNS name for the admin site")
    parser.add_argument("--domain", default="example.com", help="site DNS name, without a scheme or port")
    generate(**vars(parser.parse_args()))
