from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from decimal import Decimal

from applications.hidata_backend.hidata_manage_backend.src.service.provider_usage_service import (
    summarize_provider_usage,
)


def task(code="wavespeed", points=20000, snapshot=None, status="success", **extra):
    return dict(
        status=status,
        cost_point=points,
        pricing_snapshot=snapshot or {},
        model__provider__code=code,
        model__provider__name=code,
        **extra,
    )


def test_provider_totals_use_settlement_cost_and_final_points():
    result = summarize_provider_usage(
        [
            task(
                snapshot={
                    "settlement_result": {"provider_cost_cny": "2000"},
                    "quote_result": {"provider_cost_cny": "3000"},
                }
            ),
            task("rayix", 100, {"quote_result": {"provider_cost_cny": "20.25"}}),
            task(
                points=99999,
                snapshot={"quote_result": {"provider_cost_cny": "200"}},
                status="pending",
            ),
            task(
                points=99999,
                snapshot={"quote_result": {"provider_cost_cny": "200"}},
                status="failed",
            ),
        ],
        [{"code": "wavespeed", "name": "WaveSpeed"}],
    )
    wavespeed = result["items"][0]
    assert wavespeed["consumed_points"] == 20000
    assert wavespeed["total_cost_cny"] == "2000.00"
    assert wavespeed["settled_cost_cny"] == "2000.00"
    assert wavespeed["estimated_cost_cny"] == "0.00"
    assert wavespeed["pending_count"] == 1
    assert wavespeed["failed_count"] == 1
    assert result["totals"]["consumed_points"] == 20100
    assert result["totals"]["total_cost_cny"] == "2020.25"


def test_missing_cost_is_distinct_from_zero_and_snapshot_keeps_historical_provider():
    result = summarize_provider_usage(
        [
            task(
                "new-provider",
                snapshot={
                    "provider": {"code": "wavespeed", "name": "WaveSpeed"},
                    "settlement_result": {"provider_cost_cny": "0"},
                },
            ),
            task(snapshot={}),
            task(snapshot={"settlement_result": {"provider_cost_cny": "NaN"}}),
        ],
        [],
    )
    assert len(result["items"]) == 1
    assert result["items"][0]["provider_code"] == "wavespeed"
    assert result["items"][0]["missing_cost_tasks"] == 2
    assert result["totals"]["total_cost_cny"] == "0.00"


def test_vendor_success_after_platform_failure_includes_cost_but_not_user_points():
    result = summarize_provider_usage(
        [
            task(
                status="failed",
                snapshot={"settlement_result": {"provider_cost_cny": "2.55"}},
            ),
            task(
                snapshot={
                    "settlement_result": {
                        "provider_cost_cny": "3.66",
                        "fallback": "frozen_quote",
                    }
                }
            ),
        ],
        [],
    )
    assert result["totals"]["consumed_points"] == 20000
    assert result["totals"]["estimated_cost_cny"] == "3.66"
    assert result["totals"]["settled_cost_cny"] == "2.55"


def test_money_sums_decimal_values_without_float_error():
    result = summarize_provider_usage(
        [
            task(snapshot={"settlement_result": {"provider_cost_cny": value}})
            for value in ["0.1", "0.2", "0.005"]
        ],
        [],
    )
    assert result["totals"]["total_cost_cny"] == "0.31"
    assert Decimal(result["totals"]["total_cost_cny"]) == Decimal("0.31")


def test_empty_report_still_has_numeric_totals():
    result = summarize_provider_usage([], [])
    assert result["items"] == []
    assert result["totals"]["consumed_points"] == 0
    assert result["totals"]["total_cost_cny"] == "0.00"
