"""Original-price quotes and receipts must remain exact and fail closed."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import supplier_runtime, import_supplier
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain, tick
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service as runtime
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


ORIGINAL = {"source": "hispeed_supplier_original", "module": "hispeed", "sale": {"mode": "multiplier", "multiplier": "1"}}
CONFIG = {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
          "quote_rule": {"strategy": "provider_quote", "quote_amount_cny": "0.03"},
          "settlement_rule": {"strategy": "provider_quote", "usd_cny_rate": "7"}}


@pytest.fixture
def original_quote(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny="0.01", minimum_charge_points=10, target_margin_rate="0.6", usd_cny_rate="7"))
    return PricingService.calculate_quote(CONFIG, {}, [], "hello", commercial=ORIGINAL)


@pytest.mark.parametrize("cost, points", [("0", 0), ("0.00001", 1), ("0.01", 1),
    ("0.0100000000000000000000000000001", 2), ("0.01234", 2), ("0.03", 3)])
def test_original_receipt_uses_exact_unit_rounding_without_retail_minimum(original_quote, cost, points):
    settled = PricingService.calculate_settlement(original_quote.pricing_snapshot, {"usage": {"provider_cost_cny": cost}})
    assert original_quote.point == 3
    assert settled.point == points
    assert settled.provider_cost_cny == settled.sale_amount_cny == Decimal(cost)
    assert Decimal(settled.pricing_snapshot["settlement_result"]["sale_amount_cny"]) == Decimal(cost)


def test_original_mode_does_not_inherit_configured_sale_markup(original_quote):
    snapshot = deepcopy(original_quote.pricing_snapshot)
    snapshot["commercial"]["sale"] = {"mode": "fixed", "unit_price_cny": "100"}
    result = PricingService.calculate_settlement(snapshot, {"provider_cost_cny": "0.01234"})
    assert result.point == 2 and result.sale_amount_cny == Decimal("0.01234")


@pytest.mark.parametrize("receipt", [{}, {"provider_cost_usd": "0.01"}, {"provider_cost_cny": None},
    {"provider_cost_cny": True}, {"provider_cost_cny": "NaN"}, {"provider_cost_cny": "Infinity"},
    {"provider_cost_cny": "-0.01"}, {"provider_cost_cny": "92233720368547758.08"},
    {"provider_cost_cny": "1e999999999"}])
def test_original_settlement_rejects_missing_invalid_or_unstorable_receipts(original_quote, receipt):
    with pytest.raises(BusinessException) as error:
        PricingService.calculate_settlement(original_quote.pricing_snapshot, {"usage": receipt})
    assert error.value.status_code == 502


def test_original_snapshot_must_keep_cny_currency(original_quote):
    snapshot = deepcopy(original_quote.pricing_snapshot)
    snapshot["model_pricing"]["currency"] = "USD"
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(snapshot, {"provider_cost_cny": "0.01"})


@pytest.mark.parametrize("cost", ["92233720368547758.08", "1e999999999"])
def test_unstorable_original_quote_is_rejected_before_task_creation(original_quote, cost):
    config = deepcopy(CONFIG)
    config["quote_rule"]["quote_amount_cny"] = cost
    with pytest.raises(BusinessException) as error:
        PricingService.calculate_quote(config, {}, [], "hello", commercial=ORIGINAL)
    assert error.value.status_code == 502


def test_settlement_keeps_accepted_point_unit_after_policy_change(monkeypatch, original_quote):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: pytest.fail("must use accepted pricing snapshot"))
    snapshot = deepcopy(original_quote.pricing_snapshot)
    snapshot["policy"]["point_value_cny"] = "0.03"
    settled = PricingService.calculate_settlement(snapshot, {"provider_cost_cny": "0.0900000000000000000000000000001"})
    assert settled.point == 4


def _live_quote(monkeypatch, quote):
    monkeypatch.setattr(runtime, "runtime_payload", lambda *args: {})
    monkeypatch.setattr("applications.hidata_backend.hidata_common_backend.src.service.open_media_connection_service.snapshot", lambda _: {})
    monkeypatch.setattr(runtime.aiend_client, "open_media", lambda *args: quote)
    return runtime.quoted_config(SimpleNamespace(catalog={}, upstream_model="test"), CONFIG, {}, [], "hello", Decimal("7"))


@pytest.mark.parametrize("quote, expected", [
    ({"effective_total_rmb": "0.08", "max_effective_total_rmb": "0.03", "required_freeze_rmb": "0.05"}, "0.08"),
    ({"effective_total_rmb": "0.03", "max_effective_total_rmb": "0.08", "required_freeze_rmb": "0.05"}, "0.08"),
    ({"effective_total_rmb": "0.03", "max_effective_total_rmb": "0.05", "required_freeze_rmb": "0.08"}, "0.08"),
    ({"effective_total_rmb": "0.08"}, "0.08"),
])
def test_reserve_covers_every_supplied_supplier_amount(monkeypatch, quote, expected):
    result = _live_quote(monkeypatch, quote)
    assert result["quote_rule"]["quote_amount_cny"] == expected
    assert result["provider_price_snapshot"]["supplier_estimate_cny"] == quote["effective_total_rmb"]


@pytest.mark.parametrize("quote", [None, [], {}, {"required_freeze_rmb": "0.1"},
    {"effective_total_rmb": "0"}, {"effective_total_rmb": None}, {"effective_total_rmb": True},
    {"effective_total_rmb": "NaN"}, {"effective_total_rmb": "Infinity"}, {"effective_total_rmb": "-0.01"},
    {"effective_total_rmb": "0.03", "required_freeze_rmb": None},
    {"effective_total_rmb": "0.03", "max_effective_total_rmb": "NaN"}])
def test_invalid_quote_fails_before_reserving_points(monkeypatch, quote):
    with pytest.raises(BusinessException) as error:
        _live_quote(monkeypatch, quote)
    assert error.value.status_code == 503


def test_actual_ledger_obeys_default_markup_with_nondefault_retail_policy(supplier_runtime, monkeypatch):
    env, manager, _, _ = supplier_runtime
    import_supplier(manager)
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny="0.01", minimum_charge_points=10, target_margin_rate="0.6", usd_cny_rate="7"))
    _, key = make_app(env, "original-pricing")
    response = env.external.post("/api/open/v1/generations", headers=auth(key),
        json={"model": "test-image", "prompt": "hello", "max_points": 5})
    assert response.status_code == 202, response.text
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    assert task.quoted_point == 5
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 5)
    GenerateService.execute_task(task.pk)
    tick(task)
    env.wallet.refresh_from_db()
    assert task.status == "success" and task.cost_point == 2
    assert (env.wallet.balance, env.wallet.frozen_balance) == (48, 0)


@pytest.mark.parametrize("status", [403, 404, 422])
def test_supplier_lookup_rejection_keeps_reservation_and_recovers_same_paid_job(supplier_runtime, status):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "lookup-recovery")
    response = env.external.post("/api/open/v1/generations", headers=auth(key),
        json={"model": "test-image", "prompt": "hello"})
    assert response.status_code == 202, response.text
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    GenerateService.execute_task(task.pk)
    state["query_status"] = status
    tick(task)
    env.wallet.refresh_from_db()
    assert task.status == "pending" and task.provider_task_id == "paid-test-image"
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 5)
    assert not PointTransaction.objects.filter(transaction_type="task_refund").exists()
    state["query_status"] = None
    tick(task)
    assert task.status == "success" and task.cost_point == 2
    assert len([c for c in calls if c[1] == "/api/v1/model-runtime/invoke"]) == 1


def test_confirmed_supplier_failure_refunds_reserved_points_once(supplier_runtime):
    env, manager, _, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "confirmed-failure")
    response = env.external.post("/api/open/v1/generations", headers=auth(key),
        json={"model": "test-image", "prompt": "hello"})
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    GenerateService.execute_task(task.pk)
    state["failed"] = True
    tick(task)
    GenerateService.execute_task(task.pk)
    env.wallet.refresh_from_db()
    assert task.status == "failed" and task.cost_point == 0
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert PointTransaction.objects.filter(transaction_type="task_refund").count() == 1


def test_unwrapped_failed_video_receipt_releases_hold_only_for_confirmed_task(supplier_runtime):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "video-failure")
    response = env.external.post("/api/open/v1/generations", headers=auth(key),
        json={"model": "test-video", "prompt": "hello"})
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    GenerateService.execute_task(task.pk)
    failed = {"id": "paid-test-video", "is_final": True, "status": "failed", "failure_definitive": True,
              "refunded": True, "error": "生成失败，请稍后重试", "reference_media": {"images": {"accepted": 1}}}
    for change in ({"id": "wrong"}, {"is_final": False}, {"failure_definitive": False}, {"code": 500}):
        state["query_body"] = {**failed, **change}
        tick(task)
        env.wallet.refresh_from_db()
        assert task.status == "pending" and env.wallet.frozen_balance == 5
    state["query_body"] = failed
    tick(task)
    GenerateService.execute_task(task.pk)
    env.wallet.refresh_from_db()
    assert task.status == "failed" and task.cost_point == 0
    assert task.provider_task_id == task.result_summary["_provider_job"]["provider_task_id"] == "paid-test-video"
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert PointTransaction.objects.filter(transaction_type="task_refund").count() == 1
    assert sum(path.endswith("/model-runtime/invoke") for _, path, _ in calls) == 1


def test_supplier_catalog_price_refresh_preserves_model_retail_override(supplier_runtime):
    env, manager, _, state = supplier_runtime
    import_supplier(manager)
    path='/api/admin/open-platform/models/test-image/retail-price'
    changed=manager.put(path,json={'expected_version':1,'multiplier':'2.2'})
    assert changed.status_code==200,changed.text
    state['price']='0.04'
    import_supplier(manager)
    listed=manager.get('/api/admin/open-platform/models?q=test-image').json()['data']['items']
    assert len(listed)==1 and listed[0]['retail_multiplier']=='2.2'
    assert listed[0]['active_version']==3
