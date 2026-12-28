"""The retail price stays fixed if a supported fallback returns usage only."""
from copy import deepcopy
from decimal import Decimal

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import task_cost
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_manage_backend.src.service.provider_usage_service import summarize_provider_usage
from applications.hidata_backend.shared.providers.token6688_video import STABLE_PROVIDER, pricing


def case(suffix="", actual="rayix", target="rayix-seedance-2-0"):
    model = "token6688-stable-seedance-2-0" + suffix
    config = pricing(model)
    rule = dict(strategy="provider_quote", sale_basis="selected_channel_max", quote_amount_cny="18.91659738184524",
                channel_costs_cny={"first": "12.71738693295", "second": "18.91659738184524"}, usd_cny_rate="7.20")
    config.update(quote_rule=deepcopy(rule), settlement_rule=deepcopy(rule))
    snapshot = dict(policy=deepcopy(GENERATION_PRICING_POLICY), model_pricing=config,
                    provider={"code": STABLE_PROVIDER, "model_code": model},
                    commercial={"model_code": model, "media_type": "video", "source": "canvas",
                                "sale": {"mode": "multiplier", "multiplier": "1.6"}},
                    quote_context={"params": {"resolution": "720p", "duration": 15}},
                    quote_result={"provider_cost_cny": rule["quote_amount_cny"],
                                  "sale_amount_cny": "30.266555810952384", "point": 3027})
    route = dict(phase="completed", provider_code=actual, model_code=target,
                 attempted_providers=[STABLE_PROVIDER, actual])
    usage = dict(provider_name=actual, provider_task_id="example-1", provider_metadata={"model_code": target},
                 usage={"total_tokens": 324900, "output_video_duration": 15})
    return dict(pricing_snapshot=snapshot, usage=usage, quoted_point=3027,
                execution_route=route, provider_task_id="example-1")


@pytest.mark.parametrize("suffix,provider,model", [
    ("", "rayix", "rayix-seedance-2-0"),
    ("", "jinchuan", "jinchuan-seedance-2-0"),
    ("-fast", "jinchuan", "jinchuan-seedance-2-0-fast"),
    ("-mini", "huoshanfangzhou", "doubao-seedance-2-0-mini"),
])
@pytest.mark.parametrize("charge,expected", [({}, None), ({"provider_cost_cny": "7.25"}, Decimal("7.25")),
                                             ({"provider_cost_usd": "0.5"}, Decimal("3.6")),
                                             ({"provider_cost_cny": "0"}, Decimal("0"))])
def test_cross_provider_retail_and_cost_are_independent(suffix, provider, model, charge, expected):
    data = case(suffix, provider, model)
    data["usage"]["usage"].update(charge)
    before = deepcopy(data)
    result = PricingService.calculate_settlement(**data)
    assert result == PricingService.calculate_settlement(**data) and data == before
    assert result.point == 3027 and result.sale_amount_cny == Decimal("30.266555810952384")
    assert result.provider_cost_cny == expected
    record = result.pricing_snapshot["settlement_result"]
    assert record["execution_provider"] == provider and record["execution_model"] == model
    assert record["usage"] == data["usage"] and record["pricing_cost_basis_cny"] == "18.91659738184524"
    assert record["cost_source"] == ("missing" if expected is None else "supplier_receipt")
    assert "fallback" not in record
    task = dict(status="success", cost_point=result.point, pricing_snapshot=result.pricing_snapshot,
                result_summary=data["usage"], model__provider__code=STABLE_PROVIDER)
    ledger = task_cost(task)
    assert ledger["provider_code"] == provider and ledger["model_code"] == model
    assert ledger["cost_cny"] == expected
    assert ledger["cost_source"] == ("missing" if expected is None else "settled")
    row, = summarize_provider_usage([task], [])["items"]
    assert row["provider_code"] == provider and row["consumed_points"] == 3027
    assert row["missing_cost_tasks"] == int(expected is None)
    assert Decimal(row["estimated_cost_cny"]) == 0
    assert Decimal(row["settled_cost_cny"]) == (expected or 0)


@pytest.mark.parametrize("path,value", [
    ("execution_route", None), ("execution_route.phase", "polling"), ("execution_route.model_code", "wrong"),
    ("execution_route.provider_code", "jinchuan"), ("usage.provider_name", "unknown"),
    ("provider_task_id", "different"), ("usage.provider_task_id", ""), ("quoted_point", 100),
    ("usage.provider_metadata.model_code", "another"), ("usage.provider_metadata.task_status", "failed"),
    ("pricing_snapshot.provider.code", "different"), ("pricing_snapshot.quote_result.point", False),
    ("pricing_snapshot.quote_result.provider_cost_cny", "1"), ("pricing_snapshot.locked_quote", {"quoted_point": 4}),
    ("pricing_snapshot.model_pricing.settlement_rule.channel_costs_cny", {"other": "22"}),
    ("usage.usage.provider_cost_cny", "-1"), ("usage.usage.provider_cost_cny", "NaN"),
    ("usage.usage.provider_cost_cny", True), ("usage.usage.provider_cost_usd", "Infinity"),
])
def test_no_charge_on_unmatched_evidence(path, value):
    data = case()
    parts = path.split(".")
    field = data
    for name in parts[:-1]:
        field = field[name]
    field[parts[-1]] = value
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(**data)


def test_development_locked_quote_without_provider_block():
    data = case()
    del data["pricing_snapshot"]["provider"]
    data["pricing_snapshot"]["locked_quote"] = {"quoted_point": 3027}
    assert PricingService.calculate_settlement(**data).point == 3027


def test_same_channel_still_requires_receipt():
    data = case("", STABLE_PROVIDER, "token6688-stable-seedance-2-0")
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(**data)
    data["usage"]["usage"]["provider_cost_cny"] = "8"
    settled = PricingService.calculate_settlement(**data)
    assert settled.point == 3027 and settled.provider_cost_cny == Decimal(8)
    assert "execution_provider" not in settled.pricing_snapshot["settlement_result"]


def test_actual_receipt_price_cannot_use_fixed_quote():
    data = case()
    data["pricing_snapshot"]["model_pricing"]["settlement_rule"]["sale_basis"] = "actual_receipt"
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(**data)
