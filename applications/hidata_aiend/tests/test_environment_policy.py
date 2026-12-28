from types import SimpleNamespace

import pytest

from applications.hidata_aiend.src.config import runtime_settings as config


@pytest.mark.parametrize("environment", ["integration", "staging", "production"])
def test_real_environment_refuses_ai_mock(monkeypatch, environment):
    monkeypatch.setattr(
        config,
        "settings",
        SimpleNamespace(APP_ENV=environment, INTEGRATION_MOCK_ENABLED=True),
    )
    with pytest.raises(RuntimeError, match="INTEGRATION_MOCK_ENABLED"):
        config.validate_runtime_settings()


@pytest.mark.parametrize("environment", ["development", "test"])
def test_local_ai_mock_is_explicitly_allowed(monkeypatch, environment):
    monkeypatch.setattr(
        config,
        "settings",
        SimpleNamespace(APP_ENV=environment, INTEGRATION_MOCK_ENABLED=True),
    )
    config.validate_runtime_settings()
