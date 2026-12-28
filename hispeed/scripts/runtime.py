"""Portable environment and paths. Do not inherit the parent HiData profile."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]


def load_environment(service="backend", *, docker=False):
    from dotenv import dotenv_values
    values = {}
    for path in (ROOT / "env" / f"{service}.env.example", ROOT / "env" / f"{service}.env", ROOT / ".env"):
        if path.exists():
            values.update({k: v for k, v in dotenv_values(path).items() if v is not None})
    # Drop inherited application variables; source credentials are opt-in via env/*.env.
    env = {k: v for k, v in os.environ.items() if k in {
        "PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "SSL_CERT_FILE",
    }}
    shell_keys = {"PATH", "HOME", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PWD", "OLDPWD", "TMPDIR", "SHELL"}
    values = {k: v for k, v in values.items()
              if k not in shell_keys and not k.startswith(("DEV_", "PROD_", "STAGING_", "TEST_"))}
    env.update(values)
    env.update(PYTHONPATH=str(ROOT), PYTHONUNBUFFERED="1", NO_PROXY="localhost,127.0.0.1,backend,aiend,redis,postgres", no_proxy="localhost,127.0.0.1,backend,aiend,redis,postgres")
    if docker:
        env.update(DATABASE_HOST="postgres", DATABASE_PORT="5432", REDIS_HOST="redis", REDIS_PORT="6379",
            CELERY_BROKER_URL="redis://redis:6379/0", HIDATA_AIEND_SERVICE_URL="http://aiend:8000",
            HIDATA_COMMON_BACKEND_SERVICE_URL="http://backend:8001")
    env["HISPEED_LOCAL_STORAGE_DIR"] = str(ROOT / ".runtime/media") if env.get("HISPEED_STORAGE", "local") == "local" else ""
    return env
