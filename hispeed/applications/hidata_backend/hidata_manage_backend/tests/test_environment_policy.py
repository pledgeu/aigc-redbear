import pytest

from applications.hidata_backend.hidata_manage_backend.src.config.runtime import (
    is_admin_mock_enabled,
    validate_runtime_settings,
)


@pytest.mark.parametrize("environment", ["integration", "staging", "production"])
def test_real_environment_refuses_admin_mock(monkeypatch, environment):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("ADMIN_MOCK_ENABLED", "true")
    assert not is_admin_mock_enabled()
    with pytest.raises(RuntimeError, match="ADMIN_MOCK_ENABLED"):
        validate_runtime_settings()


def test_missing_environment_fails_closed(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ADMIN_MOCK_ENABLED", "true")
    with pytest.raises(RuntimeError, match="production"):
        validate_runtime_settings()


def test_local_admin_mock_is_explicit(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ADMIN_MOCK_ENABLED", "true")
    validate_runtime_settings()
    assert is_admin_mock_enabled()
