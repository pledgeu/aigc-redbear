"""AIEND boot settings, independent of every static provider adapter."""
from applications.hidata_aiend.src.config.env import get_env


def _get_bool(key: str, default: bool) -> bool:
    raw_value = get_env(key)
    if raw_value is None:
        return default

    normalized_value = raw_value.strip().lower()
    if normalized_value in {"1", "true", "yes", "on"}:
        return True
    if normalized_value in {"0", "false", "no", "off"}:
        return False

    raise ValueError(f"{key}必须是布尔值")


class Settings:
    APP_ENV = get_env("APP_ENV", "production")
    INTEGRATION_MOCK_ENABLED = _get_bool("INTEGRATION_MOCK_ENABLED", False)

settings = Settings()


def validate_runtime_settings() -> None:
    environment = str(settings.APP_ENV or "production").strip().lower()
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
    if (
        environment in {"integration", "staging", "production"}
        and settings.INTEGRATION_MOCK_ENABLED
    ):
        raise RuntimeError(f"INTEGRATION_MOCK_ENABLED must be false in {environment}")
