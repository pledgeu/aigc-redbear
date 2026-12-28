from .env import (
    get_env,
)


def _get_bool(key: str, default: bool) -> bool:
    raw_value = get_env(key)
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{key}必须是布尔值")


class Settings:
    AUTH_SESSIONS_ENABLED = _get_bool("AUTH_SESSIONS_ENABLED", False)

    """
    Canvas Backend 配置。
    """

    # ---运行环境---
    APP_ENV = get_env(
        "APP_ENV",
        "production",
    )

    # ---服务---
    SERVICE_HOST = get_env(
        "SERVICE_HOST",
        "127.0.0.1",
    )
    SERVICE_PORT = get_env(
        "SERVICE_PORT",
        "8002",
    )
    HIDATA_COMMON_BACKEND_URL = get_env(
        "HIDATA_COMMON_BACKEND_URL",
        "http://127.0.0.1:8001",
    )
    HIDATA_COMMON_BACKEND_TIMEOUT_SECONDS = get_env(
        "HIDATA_COMMON_BACKEND_TIMEOUT_SECONDS",
        "15",
    )
    HIDATA_AIEND_SERVICE_URL = get_env(
        "HIDATA_AIEND_SERVICE_URL",
        "http://127.0.0.1:8000",
    )
    CANVAS_AIEND_DIRECT_TEXT_ENABLED = _get_bool(
        "CANVAS_AIEND_DIRECT_TEXT_ENABLED", True
    )
    INTEGRATION_MOCK_ENABLED = _get_bool("INTEGRATION_MOCK_ENABLED", False)

    # ---OSS 云函数数据面---
    OSS_TRANSFER_FUNCTION_URL = get_env("OSS_TRANSFER_FUNCTION_URL", "")
    OSS_TRANSFER_FUNCTION_SECRET = get_env("OSS_TRANSFER_FUNCTION_SECRET", "")
    OSS_TRANSFER_MOCK_ENABLED = _get_bool("OSS_TRANSFER_MOCK_ENABLED", False)

    # ---PostgreSQL---
    DATABASE_USER = get_env("DATABASE_USER")
    DATABASE_PASSWORD = get_env("DATABASE_PASSWORD")
    DATABASE_HOST = get_env("DATABASE_HOST")
    DATABASE_PORT = get_env("DATABASE_PORT")
    DATABASE_NAME = get_env("DATABASE_NAME")

    # ---JWT---
    JWT_SECRET = get_env("JWT_SECRET")
    JWT_ALGORITHM = get_env(
        "JWT_ALGORITHM",
        "HS256",
    )
    JWT_PUBLIC_KEY = get_env("JWT_PUBLIC_KEY", "")
    JWT_KEY_ID = get_env("JWT_KEY_ID", "hidata-common-1")
    JWT_JWKS_URL = get_env(
        "JWT_JWKS_URL", "http://127.0.0.1:8001/.well-known/jwks.json"
    )
    JWT_ISSUER = get_env("JWT_ISSUER", "hidata-common")
    JWT_AUDIENCE = get_env("JWT_AUDIENCE", "hidata_canvas_backend")
    JWT_LEGACY_CLAIMS_ALLOWED = _get_bool(
        "JWT_LEGACY_CLAIMS_ALLOWED",
        (APP_ENV or "production").strip().lower() in {"development", "test"},
    )
    JWT_COOKIE_NAME = get_env(
        "JWT_COOKIE_NAME",
        "access_token",
    )

    # ---Redis---
    REDIS_USERNAME = get_env("REDIS_USERNAME")
    REDIS_PASSWORD = get_env("REDIS_PASSWORD")
    REDIS_HOST = get_env(
        "REDIS_HOST",
        "127.0.0.1",
    )
    REDIS_PORT = get_env(
        "REDIS_PORT",
        "6379",
    )
    REDIS_DB = get_env(
        "REDIS_DB",
        "0",
    )
    REDIS_KEY_PREFIX = get_env(
        "REDIS_KEY_PREFIX",
        "hidata_canvas_backend",
    )
    REDIS_MAX_CONNECTIONS = get_env(
        "REDIS_MAX_CONNECTIONS",
        "50",
    )
    REDIS_SOCKET_CONNECT_TIMEOUT = get_env(
        "REDIS_SOCKET_CONNECT_TIMEOUT",
        "3",
    )
    REDIS_SOCKET_TIMEOUT = get_env(
        "REDIS_SOCKET_TIMEOUT",
        "3",
    )
    REDIS_HEALTH_CHECK_INTERVAL = get_env(
        "REDIS_HEALTH_CHECK_INTERVAL",
        "30",
    )

    # ---跨域---
    CORS_ALLOWED_ORIGINS = get_env(
        "CORS_ALLOWED_ORIGINS",
        "",
    )


settings = Settings()


def validate_runtime_settings() -> None:
    environment = (settings.APP_ENV or "production").strip().lower()
    if environment not in {
        "development",
        "integration",
        "test",
        "staging",
        "production",
    }:
        raise RuntimeError(
            "APP_ENV must be development, integration, test, staging, or production"
        )
    if environment in {"integration", "staging"}:
        for name in ("INTEGRATION_MOCK_ENABLED", "OSS_TRANSFER_MOCK_ENABLED"):
            if getattr(settings, name, False):
                raise RuntimeError(f"{name} must be false in {environment}")
    if not str(settings.JWT_ISSUER or "").strip():
        raise RuntimeError("JWT_ISSUER must be configured")
    if not str(settings.JWT_AUDIENCE or "").strip():
        raise RuntimeError("JWT_AUDIENCE must be configured")
    jwt_algorithm = str(settings.JWT_ALGORITHM or "HS256").strip().upper()
    if jwt_algorithm not in {
        "HS256",
        "HS384",
        "HS512",
        "RS256",
        "RS384",
        "RS512",
    }:
        raise RuntimeError("JWT_ALGORITHM is not supported")
    if jwt_algorithm.startswith("RS"):
        if not str(settings.JWT_PUBLIC_KEY or "").strip():
            raise RuntimeError("JWT_PUBLIC_KEY must be configured for RS JWT")
        if not str(settings.JWT_KEY_ID or "").strip():
            raise RuntimeError("JWT_KEY_ID must be configured for RS JWT")
        if not str(settings.JWT_JWKS_URL or "").strip():
            raise RuntimeError("JWT_JWKS_URL must be configured for RS JWT")
    if environment == "production":
        if settings.INTEGRATION_MOCK_ENABLED:
            raise RuntimeError("INTEGRATION_MOCK_ENABLED must be false in production")
        if settings.OSS_TRANSFER_MOCK_ENABLED:
            raise RuntimeError("OSS_TRANSFER_MOCK_ENABLED must be false in production")
        if settings.CANVAS_AIEND_DIRECT_TEXT_ENABLED:
            raise RuntimeError(
                "CANVAS_AIEND_DIRECT_TEXT_ENABLED must remain false in production "
                "until durable billing is enabled"
            )
        if settings.JWT_LEGACY_CLAIMS_ALLOWED:
            raise RuntimeError("JWT_LEGACY_CLAIMS_ALLOWED must be false in production")


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": settings.DATABASE_NAME,
        "USER": settings.DATABASE_USER,
        "PASSWORD": settings.DATABASE_PASSWORD,
        "HOST": settings.DATABASE_HOST,
        "PORT": settings.DATABASE_PORT,
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "options": ("-c search_path=hidata_canvas,hidata_common,hidata_ai,public"),
        },
    }
}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
]

SECRET_KEY = settings.JWT_SECRET or "canvas-backend-development-only"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

USE_TZ = True

TIME_ZONE = "UTC"
