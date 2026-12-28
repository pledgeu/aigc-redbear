from __future__ import annotations

import os


def app_environment() -> str:
    return (os.getenv("APP_ENV") or "production").strip().lower()


def _is_truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def is_admin_mock_enabled() -> bool:
    return app_environment() in {"development", "test"} and _is_truthy(
        os.getenv("ADMIN_MOCK_ENABLED")
    )


def validate_runtime_settings() -> None:
    environment = app_environment()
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
    if environment in {"integration", "staging", "production"} and _is_truthy(
        os.getenv("ADMIN_MOCK_ENABLED")
    ):
        raise RuntimeError(f"ADMIN_MOCK_ENABLED must be false in {environment}")


def is_client_log_public_read_enabled() -> bool:
    return app_environment() != "production" and _is_truthy(
        os.getenv("CLIENT_LOG_PUBLIC_READ_ENABLED", "true")
    )
