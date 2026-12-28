from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config import (
    settings as settings_module,
)


def test_development_profile_reads_dev_prefixed_value(monkeypatch) -> None:
    values = {
        "APP_ENV": "development",
        "DEV_HIDATA_COMMON_BACKEND_SERVICE_URL": "http://127.0.0.1:8001",
        "PROD_HIDATA_COMMON_BACKEND_SERVICE_URL": "https://api.example.com",
    }

    monkeypatch.setattr(settings_module, "get_env", lambda key: values.get(key))

    assert settings_module._profile_prefix() == "DEV"
    assert (
        settings_module._get_config("HIDATA_COMMON_BACKEND_SERVICE_URL")
        == "http://127.0.0.1:8001"
    )


def test_production_profile_reads_prod_prefixed_value(monkeypatch) -> None:
    values = {
        "APP_ENV": "production",
        "DEV_HIDATA_COMMON_BACKEND_SERVICE_URL": "http://127.0.0.1:8001",
        "PROD_HIDATA_COMMON_BACKEND_SERVICE_URL": "https://api.example.com",
    }

    monkeypatch.setattr(settings_module, "get_env", lambda key: values.get(key))

    assert settings_module._profile_prefix() == "PROD"
    assert (
        settings_module._get_config("HIDATA_COMMON_BACKEND_SERVICE_URL")
        == "https://api.example.com"
    )


def test_profiled_config_falls_back_to_plain_key(monkeypatch) -> None:
    values = {
        "APP_ENV": "production",
        "API_VERSION": "1",
    }

    monkeypatch.setattr(settings_module, "get_env", lambda key: values.get(key))

    assert settings_module._get_config("API_VERSION") == "1"


def test_integration_profile_uses_test_configuration(monkeypatch) -> None:
    values = {
        "APP_ENV": "integration",
        "TEST_DATABASE_NAME": "hidata_test",
        "PROD_DATABASE_NAME": "hidata_production",
    }
    monkeypatch.setattr(settings_module, "get_env", lambda key: values.get(key))
    assert settings_module._profile_prefix() == "TEST"
    assert settings_module._get_config("DATABASE_NAME") == "hidata_test"


@pytest.mark.parametrize("environment", ["integration", "staging"])
@pytest.mark.parametrize(
    "flag",
    ["INTEGRATION_MOCK_ENABLED", "INTERNAL_MEDIA_MOCK_ENABLED", "PAYMENT_MOCK_ENABLED"],
)
def test_real_profile_refuses_service_mocks(monkeypatch, environment, flag):
    monkeypatch.setattr(
        settings_module,
        "settings",
        SimpleNamespace(APP_ENV=environment, **{flag: True}),
    )
    with pytest.raises(RuntimeError, match=flag):
        settings_module.validate_runtime_settings()
