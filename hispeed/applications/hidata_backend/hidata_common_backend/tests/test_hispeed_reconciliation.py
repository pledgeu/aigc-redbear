"""Pure checks on the day, receipt and accounting contracts. No external accounts."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.service import hispeed_reconciliation as audit  # noqa: E402


@pytest.mark.parametrize("value", [False, True, -1, .1, {}, None, "NaN", "-Infinity", "1e99999", "x"])
def test_malformed_amount_is_not_treated_as_zero(value):
    assert audit._amount(value) is None


def test_calendar_date_uses_half_open_local_day_and_bounds_examples():
    report = audit._Report(date(2026, 3, 8), "America/New_York", 15, 0)
    assert report.end.timestamp() - report.start.timestamp() == 23 * 3600
    assert report.on_day(report.start)
    assert not report.on_day(report.start - timedelta(microseconds=1))
    assert not report.on_day(report.end)
    report.flag("missing", "task", 55)
    assert report.result()["examples_truncated"] and not report.result()["examples"]


@pytest.mark.parametrize("amount,expected", [("0", 0), ("0.0101", 2), ("0.020000001", 4)])
def test_exact_receipt_and_rounding_use_locked_sale_terms(amount, expected):
    report = audit._Report(date(2026, 1, 1), "UTC", 15, 1)
    snapshot = {
        "commercial": {"source": "hispeed_cost_multiplier", "require_cost_receipt": True,
                       "sale": {"multiplier": "1.5"}},
        "policy": {"point_value_cny": "0.01"},
        "settlement_result": {
            "quoted_point": 5, "charged_point": expected, "calculated_point": expected,
            "provider_cost_cny": amount, "cost_source": "supplier_receipt",
            "usage": {"usage": {"provider_cost_cny": amount}},
        },
    }
    task = SimpleNamespace(pk=10, status="success", quoted_point=5,
                           cost_point=expected, pricing_snapshot=snapshot)
    audit._cost(report, SimpleNamespace(task=task, version=2), True)
    assert not report.errors
    assert Decimal(report.result()["totals"]["receipted_cost_cny_day"]) == Decimal(amount)
    assert Decimal(report.result()["totals"]["customer_charge_cny_day"]) == Decimal("0.01") * expected
    snapshot["settlement_result"]["usage"].clear()
    audit._cost(report, SimpleNamespace(task=task, version=2), True)
    assert report.errors == {"supplier_receipt_missing": 1}


@pytest.mark.parametrize("minutes,limit", [(0, 1), (60, -1), (15, 1001)])
def test_reject_unbounded_audit_inputs_before_accessing_database(minutes, limit):
    with pytest.raises(ValueError):
        audit.reconcile(date(2026, 1, 1), stale_minutes=minutes, limit=limit)
