from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()

from applications.hidata_backend.hidata_manage_backend.src.service.azure_cost_accounting import metered_cost
from applications.hidata_backend.hidata_manage_backend.src.service.provider_usage_service import summarize_provider_usage


def config():
    return {"tariffs": [{"deployment": "gpt-image-2", "effective_from": "2026-10-01", "version": "invoice-2026-10",
                         "usd_per_million": {"text_input": "5", "image_input": "8", "image_output": "30"}}],
            "provisional_usd_cny_rate": "7.20",
            "invoices": {"2026-10": {"cost_usd": "0.429907", "usd_cny_rate": "6.7146", "tax_rate": "0.06"}},
            "external_requests": []}


def result(text=29, image=0, output=7024, rid="request-1"):
    return {"provider_name": "azure_openai", "model": "gpt-image-2", "provider_request_id": rid,
            "usage": {"input_tokens": text + image, "output_tokens": output, "total_tokens": text + image + output,
                      "input_tokens_details": {"text_tokens": text, "image_tokens": image},
                      "output_tokens_details": {"image_tokens": output, "text_tokens": 0}}}


def task(r=None, status="success"):
    return {"status": status, "cost_point": 108, "created_at": "2026-10-21T04:24:11Z",
            "model__provider__code": "wavespeed", "model__provider__name": "WaveSpeed",
            "result_summary": r or result(), "pricing_snapshot": {"provider": {"code": "wavespeed"},
            "settlement_result": {"provider_cost_cny": "0.432", "point": 108}}}


def report(tasks, cfg=None, start=date(2026, 10, 1), end=date(2026, 10, 31)):
    return summarize_provider_usage(tasks, [], cfg or config(), start, end)


def test_supplier_receipt_corrects_identity_without_mutating_retail_ledger():
    t=task(); before=deepcopy(t)
    row=report([t])["items"][0]
    assert row["provider_code"] == "azure_openai"
    assert row["metered_cost_usd"] == "0.210865"
    assert row["total_cost_cny"] == "1.42"
    assert row["consumed_points"] == 108 and t == before


def test_exact_invoice_components_external_entries_and_no_phantom_user_tasks():
    cfg=config();cfg["external_requests"]=[{**result(26,1024,7024,"local-2"),"occurred_on":"2026-10-21","description":"本地编辑测试"}]
    data=report([task()],cfg);row=data["items"][0]
    assert row["task_count"] == row["success_count"] == row["external_request_count"] == 1
    assert row["metered_cost_usd"] == "0.429907"
    assert data["azure_accounting"]["invoices"][0]["difference_usd"] == "0.000000"
    assert data["azure_accounting"]["invoices"][0]["total_cny"] == "3.06"
    assert row["total_cost_cny"] == "2.89"


@pytest.mark.parametrize("value", [None, -1, "NaN", "Infinity", True, "1.5"])
def test_invalid_or_missing_metering_never_falls_back_to_wavespeed(value):
    r=result();r["usage"]["input_tokens_details"]["text_tokens"]=value
    row=report([task(r)])["items"][0]
    assert row["missing_cost_tasks"] == 1 and row["metered_cost_usd"] == "0.000000"
    assert row["total_cost_cny"] == "0.00"


def test_unknown_deployment_cached_usage_and_inconsistent_totals_require_reconciliation():
    r=result();r["model"]="gpt-image-2.5-sunburst"
    assert metered_cost(r,date(2026,10,21),config()) is None
    r=result();r["usage"]["input_tokens_details"]["cached_tokens"]=10
    assert metered_cost(r,date(2026,10,21),config()) is None
    r=result();r["usage"]["total_tokens"]+=1
    assert metered_cost(r,date(2026,10,21),config()) is None


def test_partial_period_filters_external_calls_and_does_not_show_whole_month_invoice():
    cfg=config();cfg["external_requests"]=[{**result(),"occurred_on":"2026-10-21"}]
    data=report([],cfg,start=date(2026,10,22))
    assert data["items"] == [] and data["azure_accounting"]["invoices"] == []


def test_duplicate_receipt_is_not_billed_twice_in_tasks_or_external_ledger():
    cfg=config();cfg["external_requests"]=[{**result(),"occurred_on":"2026-10-21"}]
    row=report([task(),task()],cfg)["items"][0]
    assert row["task_count"] == 2 and row["metered_cost_usd"] == "0.210865"
    assert row["external_request_count"] == 0
    cfg["external_requests"]*=2
    with pytest.raises(ValueError,match="unique"):
        report([],cfg)


def test_next_month_is_metered_usd_with_provisional_fx_not_confirmed_cny():
    t=task();t["created_at"]="2026-11-01T00:00:00Z"
    row=report([t],start=date(2026,11,1),end=date(2026,11,30))["items"][0]
    assert row["metered_cost_usd"] == "0.210865"
    assert row["settled_cost_cny"] == "0.00" and row["estimated_cost_cny"] == "1.52"


def test_failure_receipt_counts_vendor_cost_without_charging_user_points():
    row=report([task(status="failed")])["items"][0]
    assert row["metered_cost_usd"] == "0.210865" and row["consumed_points"] == 0
    t=task(status="failed");t["result_summary"]={};t["pricing_snapshot"]={"provider":{"code":"azure_openai"}}
    row=report([t])["items"][0]
    assert row["uncertain_failed_tasks"] == 1 and row["total_cost_cny"] == "0.00"


def test_receipt_from_checkpoint_and_legacy_settlement_wrapper():
    t=task();t["result_summary"]={};t["provider_result_snapshot__provider_name"]="azure_openai"
    for k,v in result().items():t["provider_result_snapshot__"+k]=v
    assert report([t])["items"][0]["metered_cost_usd"] == "0.210865"
    t=task();t["pricing_snapshot"]["settlement_result"]["usage"]=t.pop("result_summary")
    assert report([t])["items"][0]["metered_cost_usd"] == "0.210865"


def test_monthly_tariff_version_and_zero_usage():
    cfg=config();cfg["tariffs"].append({**cfg["tariffs"][0],"effective_from":"2026-11-01","version":"new","usd_per_million":{"text_input":"10","image_input":"16","image_output":"60"}})
    assert metered_cost(result(),date(2026,10,21),cfg)["cost_usd"] == Decimal("0.210865")
    assert metered_cost(result(),date(2026,11,21),cfg)["cost_usd"] == Decimal("0.421730")
    assert metered_cost(result(0,0,0),date(2026,10,21),cfg)["cost_usd"] == 0
