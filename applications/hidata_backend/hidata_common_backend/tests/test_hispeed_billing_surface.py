"""Customer-visible billing uses committed task charges and one report snapshot."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connections
from django.db.models.query import QuerySet

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app
from applications.hidata_backend.hidata_common_backend.tests.test_open_compat import compat, submit
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_dashboard import record, NOW
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.service import open_dashboard_service as reporting


def test_usage_snapshot_keeps_totals_and_details_consistent_during_settlement(environment, monkeypatch):
    env = environment
    path, _ = make_app(env, "snapshot")
    task = record(env, path, suffix="CONCURRENT", status="processing")
    monkeypatch.setattr(reporting.timezone, "now", lambda: NOW)
    # WAL permits a real second connection to commit while the report reads.
    with connections["default"].cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL")
        assert cursor.fetchone()[0] == "wal"
    aggregate = QuerySet.aggregate
    committed = []

    def settle():
        try:
            GenerateTask.objects.filter(pk=task.pk).update(status="success", cost_point=11)
        finally:
            connections.close_all()

    def aggregate_then_settle(query, *args, **kwargs):
        result = aggregate(query, *args, **kwargs)
        if query.model is OpenGeneration and "charged_points" in kwargs:
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(settle).result(timeout=5)
            committed.append(True)
        return result

    monkeypatch.setattr(QuerySet, "aggregate", aggregate_then_settle)
    report = reporting.usage_report(OpenGeneration.objects.filter(task=task))
    assert committed == [True]
    assert report["charged_points"] == report["models"][0]["charged_points"] == 0
    assert sum(day["charged_points"] for day in report["daily"]) == 0
    assert report["active_count"] == 1 and report["succeeded_count"] == 0
    task.refresh_from_db()
    assert task.cost_point == 11 and task.status == "success"
    # A new report sees the later commit consistently in every aggregation.
    monkeypatch.setattr(QuerySet, "aggregate", aggregate)
    next_report = reporting.usage_report(OpenGeneration.objects.filter(task=task))
    assert next_report["charged_points"] == next_report["models"][0]["charged_points"] == 11
    assert sum(day["charged_points"] for day in next_report["daily"]) == 11


@pytest.mark.parametrize("status,points,sale,capped,expected", [
    ("success", 3, "0.0201", False, "0.03"),
    ("success", 7, "0.99", True, "0.07"),
    ("failed", 0, None, False, "0.00"),
    ("cancelled", 0, None, False, "0.00"),
    ("processing", 0, None, False, None),
])
def test_billing_exposes_actual_point_equivalent_without_relabeling_supplier_cost(
    environment, status, points, sale, capped, expected,
):
    env = environment
    path, _ = make_app(env, "billing")
    task = record(env, path, suffix="AMOUNT", status=status, points=points)
    snapshot = {"commercial": {"source": "hispeed_supplier_original"},
        "policy": {"point_value_cny": "0.01"},
        "settlement_result": {"provider_cost_cny": sale, "sale_amount_cny": sale,
                              "capped_at_quote": capped}}
    GenerateTask.objects.filter(pk=task.pk).update(pricing_snapshot=snapshot)
    response = env.client.get(path+"/generations/"+task.task_id)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["charged_points"] == points
    assert result["billing"] == {
        "currency": "CNY", "price_mode": "supplier_original", "supplier_cost": sale,
        "sale_amount": sale, "point_value": "0.01", "charged_amount": expected,
        "settled": status != "processing", "capped_at_quote": capped,
    }


@pytest.mark.parametrize("policy", [None, {}, {"point_value_cny": None}, {"point_value_cny": "NaN"},
                                     {"point_value_cny": "Infinity"}, {"point_value_cny": "0"}])
def test_legacy_billing_without_valid_saved_rate_does_not_guess_current_rate(environment, policy):
    env = environment
    path, _ = make_app(env, "legacy")
    task = record(env, path, suffix="LEGACY", points=3)
    GenerateTask.objects.filter(pk=task.pk).update(pricing_snapshot={
        "commercial": {"source": "hispeed_supplier_original"}, "policy": policy})
    result = env.client.get(path+"/generations/"+task.task_id).json()
    assert result["charged_points"] == 3 and result["billing"]["settled"]
    assert result["billing"]["charged_amount"] is None
    assert result["billing"]["point_value"] is None


def test_legacy_pricing_is_not_misrepresented_as_supplier_original(environment):
    env = environment
    path, _ = make_app(env, "legacy-price")
    task = record(env, path, suffix="OTHER-PRICING", points=3)
    result = env.client.get(path+"/generations/"+task.task_id).json()
    assert result["charged_points"] == 3 and result["billing"] is None


@pytest.mark.parametrize("status,required", [("pending", True), ("processing", True),
                                            ("success", False), ("failed", False), ("cancelled", False)])
def test_reconciliation_notice_only_applies_to_unsettled_tasks(environment, status, required):
    env = environment
    path, _ = make_app(env, "reconciliation")
    task = record(env, path, suffix="RECONCILE", status=status)
    GenerateTask.objects.filter(pk=task.pk).update(
        result_summary={"_provider_job": {"reconciliation_required": True}},
        error_code="PROVIDER_RECONCILIATION_REQUIRED")
    result = env.client.get(path+"/generations/"+task.task_id).json()
    assert result["reconciliation_required"] is required
    assert not result["reconciliation_manual_required"]
    assert result["status"] in {"queued", "running", "succeeded", "failed", "cancelled"}
    assert result["billing"] is None  # A legacy fixed-price task also receives the notice.


def test_compatibility_results_preserve_billing_and_reconciliation_fields(compat):
    env, client, key = compat
    from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import auth
    accepted = submit(client, key).json()["data"]
    task = GenerateTask.objects.get(task_id=accepted["id"])
    GenerateTask.objects.filter(pk=task.pk).update(status="processing",
        error_code="PROVIDER_RECONCILIATION_REQUIRED",
        result_summary={"_provider_job": {"reconciliation_manual_required": True}}, pricing_snapshot={
            "commercial": {"source": "hispeed_supplier_original"},
            "policy": {"point_value_cny": "0.01"}})
    pending = client.get(accepted["urls"]["get"], headers=auth(key)).json()["data"]
    assert pending["status"] == "processing" and pending["reconciliation_required"]
    assert pending["reconciliation_manual_required"]
    assert pending["billing"]["charged_amount"] is None and not pending["billing"]["settled"]
    GenerateTask.objects.filter(pk=task.pk).update(status="success", cost_point=3)
    settled = client.get(accepted["urls"]["get"], headers=auth(key)).json()["data"]
    assert settled["status"] == "completed" and not settled["reconciliation_required"]
    assert not settled["reconciliation_manual_required"]
    assert settled["billing"]["charged_amount"] == "0.03" and settled["billing"]["settled"]
