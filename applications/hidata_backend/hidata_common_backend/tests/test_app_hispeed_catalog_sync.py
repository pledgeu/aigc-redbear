"""Exercise full-snapshot replacement on an isolated SQLite database, without a key."""
# ruff: noqa: E402
from decimal import Decimal
from inspect import unwrap
from unittest.mock import Mock

import pytest
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import (
    UNAVAILABLE, UNAVAILABLE_DISABLED, sync_catalog,
)
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key, read_access
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import hispeed

_connect = DatabaseWrapper.ensure_connection


@pytest.fixture
def catalog(monkeypatch, app_mode):
    config = {**connections["default"].settings_dict, "NAME": ":memory:", "HOST": "",
              "OPTIONS": {}, "ENGINE": "django.db.backends.sqlite3"}
    db = DatabaseWrapper(config, "default")
    monkeypatch.setattr(db, "ensure_connection", lambda: _connect(db))
    monkeypatch.setattr(connections._connections, "default", db)
    monkeypatch.setattr(AiService, "clear_catalog_cache", Mock())
    with db.schema_editor() as editor:
        for model in (AiProvider, AiModel, SystemConfig):
            editor.create_model(model)
    try:
        yield AiService.clear_catalog_cache
    finally:
        db.connection.close()


def card(kind="image"):
    public_id = f"sample-{kind}"
    return {
        "id": public_id, "name": f"Sample {kind}", "description": "",
        "modality": kind, "task_type": f"text_to_{kind}",
        "file_inputs": {"min_files": 0, "max_files": 0, "roles": []},
        "defaults": {}, "parameters": {}, "pricing_unit": "points",
        "protocols": {"native": {"available": True, "model": public_id,
                                 "base_path": "/api/open/v1", "submit_path": "/generations"}},
    }


def test_refresh_keeps_identity_acl_and_local_disabled_state(catalog, monkeypatch):
    monkeypatch.setenv("HISPEED_API_KEY", "not-for-the-database")
    payload = {"items": [card(), card("video")], "data": []}
    assert sync_catalog(payload) == 2
    assert AiProvider.objects.get().config == {"endpoint": hispeed.ENDPOINT}
    assert "not-for-the-database" not in str(list(AiModel.objects.values()))
    image = AiModel.objects.get(model_type="image")
    assert image.provider.code == "hispeed" and not read_access(image.code).is_hidden
    original_time = image.updated_at
    assert sync_catalog(payload) == 2
    image.refresh_from_db()
    assert image.updated_at == original_time
    catalog.assert_called_once()

    SystemConfig.objects.create(config_key=access_key(image.code), config_value={"allowed_user_ids": [42]})
    AiModel.objects.filter(model_type="video").update(status=3)
    assert sync_catalog({"items": []}) == 0
    image.refresh_from_db()
    assert image.status == UNAVAILABLE
    assert AiModel.objects.get(model_type="video").status == UNAVAILABLE_DISABLED
    payload["items"][0]["name"] = "Updated"
    assert sync_catalog(payload) == 1
    image.refresh_from_db()
    assert image.status == 1 and "Updated" in image.name
    assert read_access(image.code).allowed_user_ids == [42]
    assert AiModel.objects.get(model_type="video").status == 3
    AiProvider.objects.update(status=3)
    assert sync_catalog(payload) == 0 and AiProvider.objects.get().status == 3


def test_removed_models_are_retained_but_unavailable(catalog):
    assert sync_catalog({"items": [card(), card("video")]}) == 2
    assert sync_catalog({"items": [card("video")]}) == 1
    assert AiModel.objects.get(status=1).model_type == "video"
    assert AiModel.objects.get(status=UNAVAILABLE).model_type == "image"
    assert sync_catalog({"items": []}) == 0
    assert not AiModel.objects.filter(status=1).exists()
    assert AiModel.objects.count() == 2
    assert catalog.call_count == 3


def test_balance_model_count_excludes_revoked_and_disabled_cards(catalog):
    from applications.hidata_backend.hidata_common_backend.src.service import provider_balance_service as balances

    with connections["default"].schema_editor() as editor:
        for model in (balances.Account, balances.Call):
            editor.create_model(model)
    assert sync_catalog({"items": [card(), card("video"), card("text"), card("audio")]}) == 4
    AiModel.objects.filter(model_type__in=("video", "audio")).update(status=3)
    assert sync_catalog({"items": [card(), card("audio")]}) == 1
    report = balances.ProviderBalanceService.snapshot()
    assert [model["model_code"] for model in report["models"]] == ["hispeed-sample-image"]
    assert report["providers"][0]["model_count"] == 1
    assert sync_catalog({"items": []}) == 0
    assert balances.ProviderBalanceService.snapshot()["providers"][0]["model_count"] == 0


def test_usage_report_retains_revoked_model_history_and_excludes_legacy_tasks(catalog):
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_manage_backend.src.service.provider_usage_service import ProviderUsageService

    with connections["default"].schema_editor() as editor:
        for model in (User, GenerateTask):
            editor.create_model(model)
    assert sync_catalog({"items": [card()]}) == 1
    model = AiModel.objects.get()
    legacy = AiModel.objects.create(
        provider=AiProvider.objects.create(code="legacy", name="旧服务商"),
        code="legacy-image", name="旧模型", model_type="image",
    )
    user = User.objects.create(account="local", password_hash="unused")
    for entry in (model, legacy):
        GenerateTask.objects.create(
            task_id=entry.code, user=user, model=entry, status="success", task_type="text_to_image",
            cost_point=13, result_summary={"provider_name": entry.provider.code},
            pricing_snapshot={"settlement_result": {"provider_cost_cny": "0.13"}},
        )
    assert sync_catalog({"items": []}) == 0
    result = ProviderUsageService.report()
    assert [row["provider_code"] for row in result["items"]] == ["hispeed"]
    assert result["totals"]["consumed_points"] == 13
    assert result["totals"]["settled_cost_cny"] == "0.13"


@pytest.mark.parametrize("bad", [
    {"data": []}, {"items": None}, {"items": [card(), card()]},
    {"items": [dict(card(), id="bad/id")]}, {"items": [card(), {"secret": "never-log-this"}]},
])
def test_invalid_or_partial_snapshot_cannot_retire_valid_models(catalog, bad):
    assert sync_catalog({"items": [card("video")]}) == 1
    with pytest.raises(ValueError) as exc:
        sync_catalog(bad)
    assert "never-log-this" not in str(exc.value)
    assert AiModel.objects.get(status=1).model_type == "video"
    catalog.assert_called_once()


def test_conflicting_provider_is_not_rebound(catalog):
    old_provider = AiProvider.objects.create(code="legacy", name="旧服务商")
    original = AiModel.objects.create(
        provider=old_provider, code=hispeed.catalog_model(card())["code"], model_type="image", name="旧模型",
    )
    with pytest.raises(ValueError, match="冲突"):
        sync_catalog({"items": [card("video"), card()]})
    assert AiProvider.objects.get().pk == old_provider.pk
    assert AiModel.objects.get().pk == original.pk
    catalog.assert_not_called()


def test_write_failure_rolls_back_removals_and_cache_invalidation(catalog, monkeypatch):
    assert sync_catalog({"items": [card()]}) == 1
    monkeypatch.setattr(AiModel.objects, "bulk_create", Mock(side_effect=RuntimeError("write failed")))
    with pytest.raises(RuntimeError, match="write failed"):
        sync_catalog({"items": [card("video")]})
    assert AiModel.objects.get(status=1).model_type == "image"
    catalog.assert_called_once()


def test_admin_pricing_uses_live_cost_and_respects_module_multipliers(catalog, monkeypatch):
    from applications.hidata_backend.hidata_manage_backend.src.controller import commercial_controller as admin

    monkeypatch.setattr(admin, "audit", Mock())
    monkeypatch.setattr(admin.PricingService, "calculate_quote", lambda **kwargs: pytest.fail("unexpected quote"))
    seedance = dict(card("video"), id=hispeed.MODEL_ID)
    assert sync_catalog({"items": [card(), seedance]}) == 2
    model = AiModel.objects.get(code=hispeed.CODE)
    AiModel.objects.create(code="legacy", name="旧模型", model_type="video")
    listing = unwrap(admin.list_pricing)(module="canvas", keyword="").data
    assert len(listing["items"]) == 2
    for item in listing["items"]:
        assert not item["has_cost_override"] and item["sale"] == hispeed.SALE
        assert item["sample"] is None and item["error"] is None
        assert "HiSpeed" in item["cost_source"] and "hispeed" not in item["cost_config"]
        assert item["cost_config"]["quote_rule"] == {"strategy": "provider_quote"}
    save = unwrap(admin.save_pricing)
    body = tariffs.ModuleTariff(sale={"mode": "multiplier", "multiplier": "1.25"})
    saved = save("canvas", model.code, body, None).data
    assert saved["sale"]["multiplier"] == "1.25" and saved["revision"] == 1
    admin.audit.assert_called_once()
    with pytest.raises(BusinessException, match="其他管理员"):
        save("canvas", model.code, body, None)
    for rejected in (
        tariffs.ModuleTariff(sale={"mode": "fixed", "unit_price_cny": "1.2"}),
        tariffs.ModuleTariff(sale=hispeed.SALE, cost_config=hispeed.pricing()),
    ):
        with pytest.raises(BusinessException, match="只能设置售价倍率"):
            save("canvas", model.code, rejected, None)

    config, context = tariffs.commercial_context(
        module="canvas", model_code=model.code, media_type="video", pricing_config=model.pricing_config,
    )
    assert "hispeed" not in config and "hispeed" in model.pricing_config
    assert tariffs.apply_sale_rule(Decimal("2"), context, {}) == Decimal("2.50")
    assert sync_catalog({"items": []}) == 0
    assert not unwrap(admin.list_pricing)(module="canvas", keyword="").data["items"]
    with pytest.raises(BusinessException, match="模型不存在"):
        save("canvas", model.code, body, None)


def test_public_redbear_directory_respects_visibility_and_returns_only_names_and_types(catalog, monkeypatch):
    monkeypatch.setattr(hispeed, "PROVIDER_CODE", "redbearhub")
    monkeypatch.setattr(hispeed, "PREFIX", "redbearhub-")
    monkeypatch.setattr(hispeed, "REDBEARHUB", True)
    monkeypatch.setattr(hispeed, "DISPLAY_NAME", "RedBear Hub")
    sync_catalog({"items": [card(kind) for kind in ("image", "video", "text", "audio")]})
    for kind, rule in [("text", {"allowed_user_ids": [42]}), ("audio", {"is_hidden": True})]:
        SystemConfig.objects.create(config_key=access_key("redbearhub-sample-" + kind), config_value=rule)
    AiModel.objects.filter(model_type="image").update(status=3)
    assert AiService.public_model_directory().model_dump() == {
        "items": [{"name": "Sample video", "code": "redbearhub-sample-video", "model_type": "video"}],
    }
    AiProvider.objects.filter(code="redbearhub").update(status=3)
    assert not AiService.public_model_directory().items
