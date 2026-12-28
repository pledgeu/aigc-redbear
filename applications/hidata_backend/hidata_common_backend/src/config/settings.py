from applications.hidata_backend.hidata_common_backend.src.config.env import get_env


def _active_environment() -> str:
    return (get_env("APP_ENV") or "").strip().lower()


def _profile_prefix() -> str:
    environment = _active_environment()
    if environment == "production":
        return "PROD"
    if environment == "staging":
        return "STAGING"
    if environment in {"integration", "test"}:
        return "TEST"
    return "DEV"


def _get_config(key: str) -> str | None:
    profiled_value = get_env(f"{_profile_prefix()}_{key}")
    if profiled_value is not None:
        return profiled_value

    return get_env(key)


def _get_bool(key: str) -> bool | None:
    raw_value = _get_config(key)
    if raw_value is None or raw_value == "":
        return None

    normalized_value = raw_value.strip().lower()
    if normalized_value in {"1", "true", "yes", "on"}:
        return True
    if normalized_value in {"0", "false", "no", "off"}:
        return False

    raise ValueError(f"{key} must be a boolean")


def _get_int(key: str) -> int | None:
    raw_value = _get_config(key)
    if raw_value is None or raw_value == "":
        return None

    return int(raw_value)


def _get_non_negative_int(key: str) -> int | None:
    value = _get_int(key)
    if value is None:
        return None

    return max(0, value)


class Settings:
    """
    common backend settings.

    Keep this class in the same order as hidata_common_backend/.env.
    Do not provide fallback values here; every environment-specific value must
    come from .env or the deployment platform.
    """

    # ============================================================================
    SHOWCASE_ENABLED = bool(_get_bool("SHOWCASE_ENABLED") or False)
    OPEN_PLATFORM_SUBMISSIONS_PER_MINUTE = _get_int("OPEN_PLATFORM_SUBMISSIONS_PER_MINUTE")
    OPEN_PLATFORM_APPLICATION_CONCURRENCY = _get_int("OPEN_PLATFORM_APPLICATION_CONCURRENCY")
    OPEN_PLATFORM_ACCOUNT_CONCURRENCY = _get_int("OPEN_PLATFORM_ACCOUNT_CONCURRENCY")
    OPEN_PLATFORM_WEBHOOK_QUEUE = _get_config("OPEN_PLATFORM_WEBHOOK_QUEUE")

    # Database
    # ============================================================================
    # --- PostgreSQL ---
    DATABASE_USER = _get_config("DATABASE_USER")
    DATABASE_PASSWORD = _get_config("DATABASE_PASSWORD")
    DATABASE_HOST = _get_config("DATABASE_HOST")
    DATABASE_PORT = _get_config("DATABASE_PORT")
    DATABASE_NAME = _get_config("DATABASE_NAME")

    # --- Redis ---
    REDIS_USERNAME = _get_config("REDIS_USERNAME")
    REDIS_PASSWORD = _get_config("REDIS_PASSWORD")
    REDIS_HOST = _get_config("REDIS_HOST")
    REDIS_PORT = _get_config("REDIS_PORT")
    REDIS_DB = _get_config("REDIS_DB")
    REDIS_KEY_PREFIX = _get_config("REDIS_KEY_PREFIX")
    REDIS_MAX_CONNECTIONS = _get_config("REDIS_MAX_CONNECTIONS")
    REDIS_SOCKET_CONNECT_TIMEOUT = _get_config("REDIS_SOCKET_CONNECT_TIMEOUT")
    REDIS_SOCKET_TIMEOUT = _get_config("REDIS_SOCKET_TIMEOUT")
    REDIS_HEALTH_CHECK_INTERVAL = _get_config("REDIS_HEALTH_CHECK_INTERVAL")

    # --- Aliyun OSS ---
    ALIYUN_OSS_ACCESS_KEY_ID = _get_config("ALIYUN_OSS_ACCESS_KEY_ID")
    ALIYUN_OSS_ACCESS_KEY_SECRET = _get_config("ALIYUN_OSS_ACCESS_KEY_SECRET")
    ALIYUN_OSS_REGION = _get_config("ALIYUN_OSS_REGION")
    ALIYUN_OSS_BUCKET = _get_config("ALIYUN_OSS_BUCKET")
    ALIYUN_OSS_ENDPOINT = _get_config("ALIYUN_OSS_ENDPOINT")
    ALIYUN_OSS_DOMAIN = _get_config("ALIYUN_OSS_DOMAIN")
    ALIYUN_OSS_PUBLIC_ENDPOINT = _get_config("ALIYUN_OSS_PUBLIC_ENDPOINT")
    ALIYUN_OSS_PRIVATE = _get_bool("ALIYUN_OSS_PRIVATE")
    if ALIYUN_OSS_PRIVATE is None:
        ALIYUN_OSS_PRIVATE = _active_environment() == "production" or bool(ALIYUN_OSS_PUBLIC_ENDPOINT)

    # ============================================================================
    # Queue
    # ============================================================================
    # --- Celery ---
    CELERY_BROKER_URL = _get_config("CELERY_BROKER_URL")
    CELERY_TASK_DEFAULT_QUEUE = _get_config("CELERY_TASK_DEFAULT_QUEUE")
    CELERY_MAINTENANCE_QUEUE = _get_config("CELERY_MAINTENANCE_QUEUE")
    CELERY_BROKER_VISIBILITY_TIMEOUT = _get_config("CELERY_BROKER_VISIBILITY_TIMEOUT")
    CELERY_TASK_SOFT_TIME_LIMIT = _get_config("CELERY_TASK_SOFT_TIME_LIMIT")
    CELERY_TASK_TIME_LIMIT = _get_config("CELERY_TASK_TIME_LIMIT")
    GENERATION_TASK_TIMEOUT_SECONDS = _get_int("GENERATION_TASK_TIMEOUT_SECONDS")
    CELERY_WORKER_PREFETCH_MULTIPLIER = _get_config("CELERY_WORKER_PREFETCH_MULTIPLIER")
    CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS = _get_config(
        "CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS"
    )
    CELERY_DISPATCH_RECOVERY_GRACE_SECONDS = _get_config(
        "CELERY_DISPATCH_RECOVERY_GRACE_SECONDS"
    )
    GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS = _get_int(
        "GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS"
    )
    CELERY_DISPATCH_RECOVERY_BATCH_SIZE = _get_config(
        "CELERY_DISPATCH_RECOVERY_BATCH_SIZE"
    )

    # ============================================================================
    # Services
    # ============================================================================
    # --- Runtime ---
    APP_ENV = get_env("APP_ENV")
    API_VERSION = _get_config("API_VERSION")

    # --- Backend service URLs ---
    HIDATA_AIEND_SERVICE_URL = _get_config("HIDATA_AIEND_SERVICE_URL")
    HIDATA_COMMON_BACKEND_SERVICE_URL = _get_config("HIDATA_COMMON_BACKEND_SERVICE_URL")
    HIDATA_CANVAS_BACKEND_SERVICE_URL = _get_config("HIDATA_CANVAS_BACKEND_SERVICE_URL")
    HIDATA_MANAGE_BACKEND_SERVICE_URL = _get_config("HIDATA_MANAGE_BACKEND_SERVICE_URL")

    # --- Frontend service URLs ---
    HIDATA_COMMON_FRONTEND_SERVICE_URL = _get_config(
        "HIDATA_COMMON_FRONTEND_SERVICE_URL"
    )
    HIDATA_CANVAS_FRONTEND_SERVICE_URL = _get_config(
        "HIDATA_CANVAS_FRONTEND_SERVICE_URL"
    )
    HIDATA_MANAGE_FRONTEND_SERVICE_URL = _get_config(
        "HIDATA_MANAGE_FRONTEND_SERVICE_URL"
    )

    # --- CORS ---
    CORS_ALLOWED_ORIGINS = _get_config("CORS_ALLOWED_ORIGINS")

    # --- Internal service calls ---
    INTERNAL_SERVICE_SECRET = _get_config("INTERNAL_SERVICE_SECRET")
    INTERNAL_SERVICE_ALLOWED_CALLERS = _get_config("INTERNAL_SERVICE_ALLOWED_CALLERS")
    INTERNAL_SERVICE_MAX_SKEW_SECONDS = _get_int("INTERNAL_SERVICE_MAX_SKEW_SECONDS")

    # ============================================================================
    # Auth and Security
    # ============================================================================
    # Explicit opt-in after manual schema deployment. None keeps legacy login.
    AUTH_SESSIONS_ENABLED = _get_bool("AUTH_SESSIONS_ENABLED")
    AUTH_SESSION_HASH_SECRET = _get_config("AUTH_SESSION_HASH_SECRET")
    REFRESH_TOKEN_EXPIRE_DAYS = _get_int("REFRESH_TOKEN_EXPIRE_DAYS")
    REFRESH_ROTATION_GRACE_SECONDS = _get_int("REFRESH_ROTATION_GRACE_SECONDS")

    # --- JWT ---
    JWT_SECRET = _get_config("JWT_SECRET")
    JWT_ALGORITHM = _get_config("JWT_ALGORITHM")
    JWT_PRIVATE_KEY = _get_config("JWT_PRIVATE_KEY")
    JWT_PUBLIC_KEY = _get_config("JWT_PUBLIC_KEY")
    JWT_KEY_ID = _get_config("JWT_KEY_ID")
    JWT_EXPIRE_MINUTES = _get_config("JWT_EXPIRE_MINUTES")
    JWT_ISSUER = _get_config("JWT_ISSUER")
    JWT_AUDIENCE = _get_config("JWT_AUDIENCE")
    JWT_AUDIENCES = _get_config("JWT_AUDIENCES")
    JWT_LEGACY_CLAIMS_ALLOWED = _get_bool("JWT_LEGACY_CLAIMS_ALLOWED")
    AUTH_PUBLIC_BASE_URL = _get_config("AUTH_PUBLIC_BASE_URL")

    # --- Cookie ---
    COOKIE_SECURE = _get_bool("COOKIE_SECURE")
    COOKIE_DOMAIN = _get_config("COOKIE_DOMAIN") or None

    # --- File security scan ---
    FILE_MALWARE_SCAN_ENABLED = _get_bool("FILE_MALWARE_SCAN_ENABLED")
    FILE_MALWARE_SCAN_REQUIRED = _get_bool("FILE_MALWARE_SCAN_REQUIRED")
    CLAMAV_HOST = _get_config("CLAMAV_HOST")
    CLAMAV_PORT = _get_int("CLAMAV_PORT")
    CLAMAV_TIMEOUT_SECONDS = _get_int("CLAMAV_TIMEOUT_SECONDS")
    FILE_DELETE_GRACE_DAYS = _get_non_negative_int("FILE_DELETE_GRACE_DAYS")

    # ============================================================================
    # Payment
    # ============================================================================
    # --- Common payment ---
    PAYMENT_PUBLIC_BASE_URL = _get_config("PAYMENT_PUBLIC_BASE_URL")
    PAYMENT_SANDBOX_ENABLED = _get_config("PAYMENT_SANDBOX_ENABLED")
    PAYMENT_MOCK_ENABLED = _get_bool("PAYMENT_MOCK_ENABLED")
    PAYMENT_GATEWAY_REQUIRED = _get_bool("PAYMENT_GATEWAY_REQUIRED") is True

    # --- Alipay ---
    ALIPAY_ENABLED = _get_bool("ALIPAY_ENABLED")
    ALIPAY_APP_ID = _get_config("ALIPAY_APP_ID")
    ALIPAY_PRIVATE_KEY = _get_config("ALIPAY_PRIVATE_KEY")
    ALIPAY_PUBLIC_KEY = _get_config("ALIPAY_PUBLIC_KEY")
    ALIPAY_GATEWAY_URL = _get_config("ALIPAY_GATEWAY_URL")
    ALIPAY_NOTIFY_URL = _get_config("ALIPAY_NOTIFY_URL")
    ALIPAY_RETURN_URL = _get_config("ALIPAY_RETURN_URL")
    ALIPAY_METHOD = _get_config("ALIPAY_METHOD")
    ALIPAY_PRODUCT_CODE = _get_config("ALIPAY_PRODUCT_CODE")

    # --- WeChat Pay ---
    WECHAT_PAY_ENABLED = _get_bool("WECHAT_PAY_ENABLED")
    WECHAT_PAY_APP_ID = _get_config("WECHAT_PAY_APP_ID")
    WECHAT_PAY_MCH_ID = _get_config("WECHAT_PAY_MCH_ID")
    WECHAT_PAY_MCH_SERIAL_NO = _get_config("WECHAT_PAY_MCH_SERIAL_NO")
    WECHAT_PAY_MCH_PRIVATE_KEY = _get_config("WECHAT_PAY_MCH_PRIVATE_KEY")
    WECHAT_PAY_PLATFORM_PUBLIC_KEY = _get_config("WECHAT_PAY_PLATFORM_PUBLIC_KEY")
    WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID = _get_config("WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID")
    WECHAT_PAY_API_V3_KEY = _get_config("WECHAT_PAY_API_V3_KEY")
    WECHAT_PAY_NOTIFY_URL = _get_config("WECHAT_PAY_NOTIFY_URL")
    WECHAT_PAY_GATEWAY_URL = _get_config("WECHAT_PAY_GATEWAY_URL")
    WECHAT_PAY_TRADE_TYPE = _get_config("WECHAT_PAY_TRADE_TYPE")

    # ============================================================================
    # Business Policy
    # ============================================================================
    # --- Mock switches ---
    INTEGRATION_MOCK_ENABLED = _get_bool("INTEGRATION_MOCK_ENABLED")
    INTERNAL_MEDIA_MOCK_ENABLED = _get_bool("INTERNAL_MEDIA_MOCK_ENABLED")

    # --- Generation quote ---
    GENERATION_QUOTE_SECRET = _get_config("GENERATION_QUOTE_SECRET")
    GENERATION_QUOTE_ALGORITHM = _get_config("GENERATION_QUOTE_ALGORITHM")
    GENERATION_QUOTE_EXPIRE_SECONDS = _get_config("GENERATION_QUOTE_EXPIRE_SECONDS")

    # --- Compatibility and deprecation ---
    LEGACY_API_SUNSET = _get_config("LEGACY_API_SUNSET")
    API_DEPRECATION_DOC_URL = _get_config("API_DEPRECATION_DOC_URL")


settings = Settings()


def validate_runtime_settings() -> None:
    environment = (settings.APP_ENV or "").strip().lower()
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
        for name in (
            "INTEGRATION_MOCK_ENABLED",
            "INTERNAL_MEDIA_MOCK_ENABLED",
            "PAYMENT_MOCK_ENABLED",
        ):
            if getattr(settings, name, False):
                raise RuntimeError(f"{name} must be false in {environment}")

    audiences = {
        item.strip()
        for item in str(settings.JWT_AUDIENCES or "").split(",")
        if item.strip()
    }

    if not str(settings.JWT_ISSUER or "").strip():
        raise RuntimeError("JWT_ISSUER must be configured")

    if settings.AUTH_SESSIONS_ENABLED:
        if len(str(settings.AUTH_SESSION_HASH_SECRET or "").encode("utf-8")) < 32:
            raise RuntimeError(
                "AUTH_SESSION_HASH_SECRET must contain at least 32 independent bytes"
            )
        if (
            not settings.REFRESH_TOKEN_EXPIRE_DAYS
            or not 1 <= settings.REFRESH_TOKEN_EXPIRE_DAYS <= 90
        ):
            raise RuntimeError("REFRESH_TOKEN_EXPIRE_DAYS must be 1..90")
        if (
            settings.REFRESH_ROTATION_GRACE_SECONDS is None
            or not 0 <= settings.REFRESH_ROTATION_GRACE_SECONDS <= 60
        ):
            raise RuntimeError("REFRESH_ROTATION_GRACE_SECONDS must be 0..60")
        if settings.JWT_LEGACY_CLAIMS_ALLOWED:
            raise RuntimeError(
                "Session enforcement requires JWT_LEGACY_CLAIMS_ALLOWED=false"
            )

    jwt_algorithm = str(settings.JWT_ALGORITHM or "").strip().upper()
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
        if not str(settings.JWT_PRIVATE_KEY or "").strip():
            raise RuntimeError("JWT_PRIVATE_KEY must be configured for RS JWT")
        if not str(settings.JWT_PUBLIC_KEY or "").strip():
            raise RuntimeError("JWT_PUBLIC_KEY must be configured for RS JWT")
        if not str(settings.JWT_KEY_ID or "").strip():
            raise RuntimeError("JWT_KEY_ID must be configured for RS JWT")

    if not str(settings.AUTH_PUBLIC_BASE_URL or "").strip():
        raise RuntimeError("AUTH_PUBLIC_BASE_URL must be configured")

    if str(settings.JWT_AUDIENCE or "").strip() not in audiences:
        raise RuntimeError("JWT_AUDIENCE must be included in JWT_AUDIENCES")

    if environment == "production":
        if settings.INTEGRATION_MOCK_ENABLED:
            raise RuntimeError("INTEGRATION_MOCK_ENABLED must be false in production")
        if settings.INTERNAL_MEDIA_MOCK_ENABLED:
            raise RuntimeError(
                "INTERNAL_MEDIA_MOCK_ENABLED must be false in production"
            )
        if settings.PAYMENT_MOCK_ENABLED:
            raise RuntimeError("PAYMENT_MOCK_ENABLED must be false in production")
        if _get_bool("PAYMENT_SANDBOX_ENABLED"):
            raise RuntimeError("PAYMENT_SANDBOX_ENABLED must be false in production")
        if len(str(settings.INTERNAL_SERVICE_SECRET or "").encode("utf-8")) < 32:
            raise RuntimeError("INTERNAL_SERVICE_SECRET must contain at least 32 bytes")
        if not settings.COOKIE_SECURE:
            raise RuntimeError("COOKIE_SECURE must be true in production")
        if settings.JWT_LEGACY_CLAIMS_ALLOWED:
            raise RuntimeError("JWT_LEGACY_CLAIMS_ALLOWED must be false in production")

        from applications.hidata_backend.hidata_common_backend.src.config.payment_client import (
            validate_payment_gateway_settings,
        )

        validate_payment_gateway_settings()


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
            "options": "-c search_path=hidata_common,hidata_ai,public",
        },
    }
}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
]

USE_TZ = True
TIME_ZONE = "UTC"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# Supplier alerts use Django's SMTP backend in the maintenance process.
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = _get_config("EMAIL_HOST") or ""
EMAIL_PORT = _get_int("EMAIL_PORT") or 587
EMAIL_HOST_USER = _get_config("EMAIL_HOST_USER") or ""
EMAIL_HOST_PASSWORD = _get_config("EMAIL_HOST_PASSWORD") or ""
EMAIL_USE_TLS = bool(_get_bool("EMAIL_USE_TLS"))
EMAIL_USE_SSL = bool(_get_bool("EMAIL_USE_SSL"))
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = _get_config("DEFAULT_FROM_EMAIL") or ""
PROVIDER_BALANCE_ALERT_EMAIL = _get_config("PROVIDER_BALANCE_ALERT_EMAIL") or ""
