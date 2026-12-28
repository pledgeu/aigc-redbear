"""Isolated catalog registration on the standalone and combined ACL layouts."""
# ruff: noqa: E402
from unittest.mock import Mock

import pytest
from django.db import connections, models
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.test.utils import isolate_apps

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model import ai_model
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key, read_access
from applications.hidata_backend.shared.providers import dreamkey, hispeed
from scripts.register_hispeed_seedance25 import main

_connect = DatabaseWrapper.ensure_connection


@pytest.fixture(params=["standalone", "combined"])
def catalog(request, monkeypatch):
    config = {**connections["default"].settings_dict, "NAME": ":memory:", "HOST": "",
              "OPTIONS": {}, "ENGINE": "django.db.backends.sqlite3"}
    db = DatabaseWrapper(config, "default")
    # The repository's external DB/network guards remain active.
    monkeypatch.setattr(db, "ensure_connection", lambda: _connect(db))
    monkeypatch.setattr(connections._connections, "default", db)
    monkeypatch.setattr(AiService, "clear_catalog_cache", Mock())
    with db.schema_editor() as editor:
        editor.create_model(ai_model.AiProvider)
        editor.create_model(ai_model.AiModel)
        if request.param == "standalone":
            editor.create_model(SystemConfig)
        else:
            with isolate_apps():
                class CombinedModel(ai_model.AiModel):
                    is_hidden = models.BooleanField(default=False)
                    allowed_user_ids = models.JSONField(default=list)
                    hidden_user_ids = models.JSONField(default=list)
                    access_control_configured = models.BooleanField(default=False)

                    class Meta:
                        app_label = "combined"

                editor.create_model(CombinedModel)
                monkeypatch.setattr(ai_model, "AiModel", CombinedModel)
    try:
        yield ai_model.AiModel
    finally:
        db.connection.close()


def set_access(model, **access):
    if hasattr(model, "is_hidden"):
        type(model).objects.filter(pk=model.pk).update(access_control_configured=True, **access)
    else:
        SystemConfig.objects.update_or_create(
            config_key=access_key(model.code), defaults={"config_value": access},
        )


def access_of(model):
    return model if hasattr(model, "is_hidden") else read_access(model.code)


def test_preview_never_connects_or_prints_credentials(monkeypatch, capsys):
    from applications.hidata_backend.hidata_common_backend.src.utils.model_display import model_display_name
    assert model_display_name(hispeed.NAME) == hispeed.NAME == "HiSpeed seedance2.5"
    monkeypatch.setenv("HISPEED_API_KEY", "must-not-be-stored")
    main([])
    output = capsys.readouterr().out
    assert hispeed.CODE in output and "must-not-be-stored" not in output
    for invalid in (["--enable"], ["--disable"], ["--apply", "--enable", "--disable"]):
        with pytest.raises(SystemExit, match="2"):
            main(invalid)


def test_registration_and_switches_preserve_admin_changes(catalog, monkeypatch):
    monkeypatch.setenv("HISPEED_API_KEY", "must-not-be-stored")
    source = catalog.objects.create(
        code=dreamkey.CODE, name=dreamkey.NAME, model_type="video",
        provider=ai_model.AiProvider.objects.create(code="dreamkey", name="DreamKey"),
    )
    set_access(source, allowed_user_ids=[42])
    main(["--apply"])
    model = catalog.objects.get(code=hispeed.CODE)
    assert model.status == 0 and model.provider.code == "hispeed"
    assert model.provider.config == {"endpoint": hispeed.ENDPOINT}
    assert model.default_params == hispeed.DEFAULT_PARAMS and model.pricing_config == hispeed.pricing()
    assert model.input_types == ["text", "image", "video", "audio"]
    assert access_of(model).allowed_user_ids == [42]
    AiService.clear_catalog_cache.assert_called_once()

    set_access(model, allowed_user_ids=[], hidden_user_ids=[99])
    catalog.objects.filter(pk=model.pk).update(name="自定义", pricing_config={"custom": True})
    main(["--apply", "--enable"])
    main(["--apply"])
    model = catalog.objects.get(code=hispeed.CODE)
    assert model.status == 1 and model.name == "自定义" and model.pricing_config == {"custom": True}
    assert access_of(model).hidden_user_ids == [99]
    main(["--apply", "--disable"])
    assert catalog.objects.get(pk=model.pk).status == 0
    assert access_of(catalog.objects.get(pk=source.pk)).allowed_user_ids == [42]


@pytest.mark.parametrize("source_exists", [True, False])
def test_unconfigured_source_defaults_to_hidden(catalog, source_exists):
    if source_exists:
        catalog.objects.create(
            code=dreamkey.CODE, model_type="video", name=dreamkey.NAME,
            provider=ai_model.AiProvider.objects.create(code="dreamkey", name="DreamKey"),
        )
    main(["--apply", "--enable"])
    model = catalog.objects.get(code=hispeed.CODE)
    assert model.status == 1 and access_of(model).is_hidden


def test_conflicting_model_rolls_back_new_provider(catalog):
    catalog.objects.create(code=hispeed.CODE, name="原模型", model_type="video")
    with pytest.raises(ValueError, match="拒绝覆盖"):
        main(["--apply"])
    assert not ai_model.AiProvider.objects.exists()
    AiService.clear_catalog_cache.assert_not_called()


def test_disabled_provider_and_remote_database_are_untouched(catalog, monkeypatch):
    ai_model.AiProvider.objects.create(code="hispeed", name="HiSpeed", status=0)
    with pytest.raises(ValueError, match="已停用"):
        main(["--apply", "--enable"])
    assert ai_model.AiProvider.objects.get(code="hispeed").status == 0
    monkeypatch.setitem(connections["default"].settings_dict, "HOST", "db.example.test")
    with pytest.raises(ValueError, match="本地数据库"):
        main(["--apply"])
    assert not catalog.objects.exists()
