# ruff: noqa: E402
from copy import deepcopy
from decimal import Decimal

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from django.db.backends.base.base import BaseDatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
    GlobalPricingPolicySchema,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    module_pricing_service as tariffs,
)
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import (
    PricingService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import nano_banana_3


@pytest.fixture(autouse=True)
def pricing(monkeypatch):
    monkeypatch.setattr(
        BaseDatabaseWrapper,
        "ensure_connection",
        lambda *a: (_ for _ in ()).throw(AssertionError("No database allowed")),
    )
    policy = GlobalPricingPolicySchema(
        point_value_cny=".01",
        target_margin_rate=".5",
        usd_cny_rate="7",
        minimum_charge_points=1,
    )
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: policy)
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: None)


CONFIG = {
    "currency": "CNY",
    "quote_rule": {"strategy": "image", "price_matrix": {"default": {"default": ".3"}}},
    "settlement_rule": {
        "strategy": "image",
        "price_matrix": {"default": {"default": ".3"}},
    },
}


def quote(count=2):
    return PricingService.calculate_quote(
        pricing_config=deepcopy(CONFIG),
        params={"max_images": count},
        input_files=[],
        prompt="风景",
        model_code="test",
        model_type="image",
    )


def test_no_tariff_preserves_current_target_price():
    result = quote()
    assert result.point == 120
    assert result.pricing_snapshot["commercial"]["source"] == "global"


@pytest.mark.parametrize("code", nano_banana_3.CODES)
def test_nano_banana_pricing_is_canvas_only_even_with_an_explicit_tariff(monkeypatch, code):
    args = dict(model_code=code, media_type="image", pricing_config={})
    config, context = tariffs.commercial_context(module="canvas", **args)
    assert config == nano_banana_3.pricing(code)
    assert context["sale"] == nano_banana_3.SALE

    tariff = tariffs.ModuleTariff(sale=tariffs.SaleRule(multiplier="3"))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariff)
    with pytest.raises(BusinessException, match="仅在Canvas开放") as error:
        tariffs.commercial_context(module="unknown", **args)
    assert error.value.status_code == 422


def test_retired_module_settles_using_accepted_tariff(monkeypatch):
    tariff = tariffs.ModuleTariff(revision=1, sale=tariffs.SaleRule(multiplier="3"))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariff)
    snapshot = quote().pricing_snapshot
    snapshot["commercial"].update(module="retired", source="retired")
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: pytest.fail("repriced"))
    settled = PricingService.calculate_settlement(snapshot, {"output_count": 1})
    assert settled.point == 90
    assert settled.pricing_snapshot["commercial"]["module"] == "retired"


def test_live_rule_changes_only_new_quotes(monkeypatch):
    tariff = tariffs.ModuleTariff(revision=1, sale=tariffs.SaleRule(multiplier="3"))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariff)
    old = quote()
    tariff = tariffs.ModuleTariff(revision=2, sale=tariffs.SaleRule(multiplier="4"))
    assert quote().point == 240
    settled = PricingService.calculate_settlement(
        old.pricing_snapshot, {"output_count": 1}
    )
    assert settled.point == 90
    assert settled.pricing_snapshot["commercial"]["revision"] == 1


def test_fixed_price_counts_delivered_images_and_zero_outputs(monkeypatch):
    tariff = tariffs.ModuleTariff(
        sale=tariffs.SaleRule(mode="fixed", unit_price_cny="1.23")
    )
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariff)
    result = quote(count=3)
    assert result.point == 369
    assert (
        PricingService.calculate_settlement(
            result.pricing_snapshot, {"output_count": 2}
        ).point
        == 246
    )
    assert (
        PricingService.calculate_settlement(
            result.pricing_snapshot, {"output_count": 0}
        ).point
        == 0
    )


def test_cost_override_is_snapshotted(monkeypatch):
    cost = deepcopy(CONFIG)
    cost["quote_rule"]["price_matrix"]["default"]["default"] = ".1"
    cost["settlement_rule"]["price_matrix"]["default"]["default"] = ".1"
    tariff = tariffs.ModuleTariff(
        cost_config=cost, sale=tariffs.SaleRule(multiplier="2")
    )
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariff)
    result = quote()
    assert result.provider_cost_cny == Decimal(".2")
    assert result.point == 40
    assert (
        PricingService.calculate_settlement(
            result.pricing_snapshot, {"output_count": 1}
        ).point
        == 20
    )


def test_new_quotes_use_canvas_pricing():
    assert tariffs.MODULES == {"canvas": "画布"}
    assert quote().pricing_snapshot["commercial"]["module"] == "canvas"


@pytest.mark.parametrize("code", sorted(PricingService.GIF_STICKER_MODELS))
def test_sticker_surcharge_is_locked_once_for_both_delivered_files(monkeypatch, code):
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService

    def estimate(fmt):
        return PricingService.calculate_quote(
            pricing_config=CONFIG, model_code=code, model_type="image",
            params={"output_format": fmt, "gif_sticker_points": 999}, input_files=[], prompt="挥手",
        )
    base, bundle = estimate("png"), estimate("gif")
    assert bundle.point == base.point + 40
    assert bundle.provider_cost == base.provider_cost
    task = SimpleNamespace(task_type="text_to_image", params={"output_format": "gif"},
                           pricing_snapshot=bundle.pricing_snapshot)
    files = []
    monkeypatch.setattr(GenerateService, "_create_file_output", lambda **kw: kw)
    images = [{"sticker_role": "animation", "output_format": "gif", "b64_json": "animation"},
              {"sticker_role": "cover", "output_format": "png", "b64_json": "cover"}]
    summary = GenerateService._save_aiend_outputs(task, {"images": images}, files)
    assert [(f["suffix"], f["metadata"]["sticker_role"]) for f in files] == [(".gif", "animation"), (".png", "cover")]
    assert summary["output_count"] == 1 and summary["file_count"] == 2
    assert PricingService.calculate_settlement(bundle.pricing_snapshot, summary).point == base.point + 40
    legacy = {k: v for k, v in bundle.pricing_snapshot.items() if k != "gif_sticker_points"}
    assert PricingService.calculate_settlement(legacy, summary).point == base.point
    with pytest.raises(RuntimeError, match="结果不完整"):
        GenerateService._save_aiend_outputs(task, {"images": images[:1]}, [])


@pytest.mark.parametrize("code", ["gpt-image-2-image-edit", "azure-gpt-image-2-image-edit"])
def test_character_sheet_pins_one_wallet_charge_and_preserves_legacy_prices(code):
    from applications.hidata_backend.hidata_common_backend.src.service.character_sheet_pricing import PROMPT

    params = {"canvas_context": {"node_id": "character-sheet-test"}, "quality": "low", "ratio": "1:1", "size": "2k"}
    def estimate(params, prompt=PROMPT):
        return PricingService.calculate_quote(CONFIG, params, [{"role": "reference_image"}], prompt, model_code=code)
    result = estimate(params)
    assert result.point == 80
    settled = PricingService.calculate_settlement(result.pricing_snapshot, {"output_count": 1})
    assert (settled.point, settled.sale_amount_cny) == (80, Decimal(".80"))
    legacy = estimate({**params, "canvas_context": {"node_id": "character-old"}})
    assert "character_sheet_points" not in legacy.pricing_snapshot
    assert legacy.provider_cost == result.provider_cost
    assert legacy.point != 80
    for override in [{"quality": "high"}, {"max_images": 2}, {"size": "4k"}]:
        with pytest.raises(BusinessException):
            estimate({**params, **override})
    with pytest.raises(BusinessException):
        estimate(params, "其他任务")
