"""The retired provider must stay absent on fresh and archived local catalogs."""
# ruff: noqa: E402
import json
from unittest.mock import Mock

import pytest
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
from scripts import register_xiaojuzi_model as registrar

_connect = DatabaseWrapper.ensure_connection


@pytest.fixture
def catalog(monkeypatch):
    config = {**connections["default"].settings_dict, "NAME": ":memory:", "HOST": "",
              "OPTIONS": {}, "ENGINE": "django.db.backends.sqlite3"}
    db = DatabaseWrapper(config, "default")
    monkeypatch.setattr(db, "ensure_connection", lambda: _connect(db))
    monkeypatch.setattr(connections._connections, "default", db)
    monkeypatch.setattr(AiService, "clear_catalog_cache", Mock())
    # No system_configs table. Retirement must leave prices and ACLs alone.
    with db.schema_editor() as editor:
        editor.create_model(AiProvider)
        editor.create_model(AiModel)
    try:
        yield db
    finally:
        db.connection.close()


def test_preview_and_apply_never_create_missing_provider(catalog, capsys):
    registrar.register()
    assert json.loads(capsys.readouterr().out) == {"models": []}
    registrar.register(apply=True)
    assert not AiProvider.objects.exists()
    assert not AiModel.objects.exists()
    AiService.clear_catalog_cache.assert_not_called()


def test_only_active_matching_models_are_disabled_once(catalog):
    retired = AiProvider.objects.create(code="xiaojuzi", name="小橘子", status=3)
    other = AiProvider.objects.create(code="other", name="Other")
    for code, provider, status in (
        (registrar.MODEL_CODE, retired, 3),
        (registrar.FULL_MODEL_CODE, other, 1),
        (registrar.A1_MODEL_CODE, retired, 1),
        (registrar.STABLE_MODEL_CODE, retired, 1),
        ("unrelated", retired, 1),
    ):
        AiModel.objects.create(provider=provider, code=code, status=status, name=code,
                               model_type="video", pricing_config={"old_price": 123})
    providers = list(AiProvider.objects.order_by("id").values())
    expected = list(AiModel.objects.order_by("id").values())
    for row in expected:
        if row["code"] in {registrar.A1_MODEL_CODE, registrar.STABLE_MODEL_CODE}:
            row["status"] = 0
    for _ in range(2):
        registrar.register(apply=True)
        assert list(AiProvider.objects.order_by("id").values()) == providers
        assert list(AiModel.objects.order_by("id").values()) == expected
    AiService.clear_catalog_cache.assert_called_once_with()


def test_apply_keeps_local_database_guard(catalog):
    catalog.settings_dict["HOST"] = "remote.invalid"
    with pytest.raises(ValueError, match="仅允许初始化本地数据库"):
        registrar.register(apply=True)
