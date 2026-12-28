"""Exercise accounting transactions against an isolated SQLite database; no live services."""
from datetime import datetime, timedelta, timezone as tz
from decimal import Decimal
import json
from unittest.mock import patch

import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()

from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from applications.hidata_backend.hidata_common_backend.src.model.provider_balance_model import (
    ProviderBalanceAccount as Account, ProviderBalanceCall as Call, ProviderBalanceTransaction as Movement,
)
from applications.hidata_backend.hidata_common_backend.src.service import provider_balance_service as service
from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import (
    ProviderBalanceService as Balances, task_cost, provider_status, usage_window,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

NOW = datetime(2026, 12, 2, 4, tzinfo=tz.utc)


@pytest.fixture(autouse=True)
def offline_services(monkeypatch):
    """Override the root fixture only to permit this private in-memory database."""
    import socket
    def deny_network(*args, **kwargs):
        raise AssertionError("No network in balance tests")
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(socket.socket, "connect_ex", deny_network)
    config = {**connections["default"].settings_dict, "ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:", "OPTIONS": {}}
    db = DatabaseWrapper(config, "default")
    monkeypatch.setattr(connections._connections, "default", db)
    with db.schema_editor() as editor:
        for model in (service.AiProvider, service.AiModel, Account, Call, Movement):
            editor.create_model(model)
    with db.cursor() as cursor:
        cursor.execute('''CREATE TABLE generate_tasks (id INTEGER PRIMARY KEY, task_id varchar(64) UNIQUE,
            task_no varchar(64), model_id bigint, status text, task_type text, created_at datetime, updated_at datetime,
            provider_result_snapshot text DEFAULT '{}', provider_succeeded_at datetime,
            pricing_snapshot text, result_summary text, provider_task_id text)''')
    yield
    db.close()


def provider(code="a"):
    return service.AiProvider.objects.create(code=code, name="供应商" + code)


def account(code="a", balance="1000", start=None):
    p = provider(code)
    a = Account.objects.create(code=code, name=p.name, balance=Decimal(balance),
                               tracking_started_at=start or NOW - timedelta(days=10), alert_email=f"{code}@example.com")
    return a


def add_task(task_id, cost="1", *, code="a", status="success", created=None, updated=None, summary=None, settled=True):
    p = service.AiProvider.objects.get(code=code)
    model, _ = service.AiModel.objects.get_or_create(code=f"{code}-{task_id}", defaults={"provider": p, "name": task_id, "model_type": "image"})
    snapshot = {"provider": {"code": code}}
    if cost is not None:
        snapshot["settlement_result" if settled else "quote_result"] = {"provider_cost_cny": cost}
    with connections["default"].cursor() as cursor:
        cursor.execute('''INSERT INTO generate_tasks(task_id,task_no,model_id,status,task_type,created_at,updated_at,pricing_snapshot,result_summary,provider_task_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''', [task_id, task_id, model.pk, status, "text_to_image",
                (created or NOW - timedelta(days=1)).astimezone(tz.utc).replace(tzinfo=None), (updated or NOW).astimezone(tz.utc).replace(tzinfo=None),
                json.dumps(snapshot), json.dumps(summary or {}), ""])


def test_ten_models_recharge_and_idempotent_accounting():
    account()
    for i in range(10):
        add_task(f"t{i}", "0.123456")
    Balances.recharge("a", "1000", "recharge-one", "7:ops", "充值凭证")
    Balances.recharge("a", "1000", "recharge-one", "7:ops", "重试")
    Balances.settle(NOW)
    Balances.settle(NOW)
    a = Account.objects.get(code="a")
    assert a.balance == Decimal("1998.765440")
    assert Call.objects.count() == 10
    assert Movement.objects.filter(kind="usage").count() == 10
    assert Movement.objects.filter(kind="recharge").count() == 1
    assert Balances.snapshot(NOW)["providers"][0]["model_count"] == 10
    for item in Movement.objects.all():
        assert item.balance_after == item.balance_before + item.amount


def test_initialization_records_actor_and_legacy_daily_cost_no_longer_charges():
    provider()
    Balances.upsert("a", {"balance": "1000", "daily_cost": "9999", "alert_email": "a@example.com"}, "7:ops")
    Balances.settle(NOW + timedelta(days=2))
    assert Account.objects.get(code="a").balance == 1000
    movement = Movement.objects.get(kind="opening")
    assert movement.amount == 1000 and movement.actor == "7:ops"


def test_recharge_rejects_key_reuse_and_invalid_amounts():
    account()
    Balances.recharge("a", "100", "one", "ops")
    with pytest.raises(BusinessException):
        Balances.recharge("a", "200", "one", "ops")
    for value in ("NaN", "Infinity", "-1", "0", True):
        with pytest.raises(BusinessException):
            Balances.recharge("a", value, "bad", "ops")
    assert Account.objects.get(code="a").balance == 1100


def test_zero_use_days_and_three_day_strict_threshold():
    for balance, warning in (("29.99", True), ("30", False), ("30.01", False)):
        data = provider_status({"balance": balance, "cost_30d": "300"}, NOW)
        assert data["average_30d"] == "10"
        assert data["alert_threshold"] == "30"
        assert data["warning"] is warning
    data = provider_status({"balance": "-12", "cost_30d": "0"}, NOW)
    assert data["balance"] == "-12" and data["days_remaining"] is None
    start, end = usage_window(NOW)
    assert start.isoformat() == "2026-11-02T00:00:00+08:00"
    assert end.isoformat() == "2026-12-02T00:00:00+08:00"


def test_history_informs_average_without_reducing_opening_balance_and_today_excluded():
    account(start=NOW - timedelta(hours=1))
    add_task("history", "300", created=NOW - timedelta(days=2))
    add_task("today", "10", created=NOW - timedelta(minutes=30))
    Balances.settle(NOW)
    p = Balances.snapshot(NOW)["providers"][0]
    assert Decimal(p["average_30d"]) == 10
    assert p["call_count_30d"] == 1
    assert Account.objects.get(code="a").balance == 990
    assert Call.objects.get(task_id="history").debited_cny == 0


def test_cost_revision_negative_balance_and_manual_override_survives_sync():
    account(balance="1")
    add_task("t", "3")
    Balances.settle(NOW)
    assert Account.objects.get(code="a").balance == -2
    Balances.correct_cost("a", "t", "2", "7:ops", "核对账单")
    Balances.settle(NOW)
    assert Account.objects.get(code="a").balance == -1
    call = Call.objects.get(task_id="t")
    assert call.cost_cny == 2 and call.cost_source == "manual"
    assert Movement.objects.get(kind="cost_correction").amount == 1


def test_pending_and_unbilled_failure_not_charged_missing_cost_is_visible():
    account()
    add_task("pending", "100", status="pending", settled=False)
    add_task("failed", "100", status="failed", settled=False)
    add_task("missing", None)
    add_task("post-fail", "2.5", status="failed")
    Balances.settle(NOW)
    p = Balances.snapshot(NOW)["providers"][0]
    assert Account.objects.get(code="a").balance == Decimal("997.5")
    assert p["missing_cost_tasks"] == 1
    assert Call.objects.get(task_id="pending").cost_cny is None


def test_estimated_cost_reconciles_to_settled_delta_and_old_missing_receipts_retry():
    account(start=NOW - timedelta(days=60))
    add_task("estimate", "5", settled=False)
    add_task("missing", None, created=NOW - timedelta(days=45))
    Balances.settle(NOW)
    with connections["default"].cursor() as cursor:
        cursor.execute("UPDATE generate_tasks SET pricing_snapshot=%s WHERE task_id=%s", [json.dumps({"provider": {"code": "a"}, "settlement_result": {"provider_cost_cny": "3"}}), "estimate"])
        cursor.execute("UPDATE generate_tasks SET pricing_snapshot=%s, updated_at=%s WHERE task_id=%s", [json.dumps({"provider": {"code": "a"}, "settlement_result": {"provider_cost_cny": "7"}}), NOW.replace(tzinfo=None), "missing"])
    Balances.settle(NOW + timedelta(days=3))
    assert Account.objects.get(code="a").balance == 990
    assert Call.objects.get(task_id="estimate").cost_source == "settled"


def test_seedance_receipt_only_debits_the_executing_channel_once():
    account("dreamkey")
    account("osprey")
    add_task("seedance-2-5", "999", code="dreamkey", summary={
        "provider_name": "osprey", "provider_metadata": {"seedance_channel": "osprey"},
        "usage": {"provider_cost_cny": "1.7654"},
    })
    Balances.settle(NOW)
    Balances.settle(NOW)
    assert Account.objects.get(code="dreamkey").balance == Decimal("1000")
    assert Account.objects.get(code="osprey").balance == Decimal("998.2346")
    call = Call.objects.get(task_id="seedance-2-5")
    assert call.provider_code == "osprey" and call.cost_source == "estimated"
    assert call.model_code == "doubao-seedance-2-5-260628"
    assert Movement.objects.filter(kind="usage").count() == 1


def test_unbound_or_incomplete_seedance_receipts_never_reuse_the_catalog_cost():
    task = dict(model__code="dreamkey-seedance-2-5", model__provider__code="dreamkey",
                status="success", pricing_snapshot={"settlement_result": {"provider_cost_cny": "999"}})
    for summary in [
        {}, {"provider_name": "osprey"},
        {"provider_name": "osprey", "provider_metadata": {"seedance_channel": "dreamkey"},
         "usage": {"provider_cost_cny": "1.7654"}},
    ]:
        result = task_cost({**task, "result_summary": summary})
        assert result["cost_cny"] is None and result["provider_code"] != "dreamkey"


def test_actual_fallback_never_charges_original_suppliers_cost():
    data = task_cost(dict(status="success", pricing_snapshot={"provider": {"code": "a"}, "settlement_result": {"provider_cost_cny": "999"}},
                         result_summary={"provider_name": "b", "model": "b-model"}))
    assert data["provider_code"] == "b"
    assert data["billable"] and data["cost_cny"] is None


def test_vendor_checkpoint_can_charge_before_platform_delivery():
    data = dict(status="processing", pricing_snapshot={"provider": {"code": "a"}, "quote_result": {"provider_cost_cny": "5"}},
                result_summary={"_provider_job": {"phase": "succeeded", "route": {"provider_code": "a"},
                                                 "result": {"provider_name": "a", "usage": {}}}})
    with patch('applications.hidata_backend.hidata_common_backend.src.service.pricing_service.PricingService.calculate_settlement', side_effect=BusinessException("missing")):
        result = task_cost(data)
    assert result["billable"] and result["cost_cny"] == 5 and result["cost_source"] == "estimated"


def test_invalid_email_and_unknown_supplier_cannot_create_accounts():
    provider()
    with pytest.raises(BusinessException):
        Balances.upsert("a", {"balance": "10", "alert_email": "invalid"})
    with pytest.raises(BusinessException):
        Balances.upsert("unknown", {"balance": "10"})
    assert Account.objects.count() == 0


def test_email_failure_retries_success_cooldown_recovery_and_recipient_isolation():
    account(balance="1")
    account("b", balance="1")
    add_task("a-history", "300")
    add_task("b-history", "300", code="b")
    Balances.settle(NOW)
    with patch('django.conf.settings.EMAIL_HOST', 'smtp.example.com'), patch('django.conf.settings.DEFAULT_FROM_EMAIL', 'ops@example.com'), patch('django.core.mail.send_mail', side_effect=RuntimeError("SMTP unavailable")):
        assert Balances.notify_low_balances(NOW) == {"sent": 0, "failed": 2}
    assert Account.objects.get(code="a").last_alert_at is None
    assert Account.objects.get(code="a").last_alert_error
    with patch('django.conf.settings.EMAIL_HOST', 'smtp.example.com'), patch('django.conf.settings.DEFAULT_FROM_EMAIL', 'ops@example.com'), patch('django.core.mail.send_mail', return_value=1) as send:
        assert Balances.notify_low_balances(NOW + timedelta(minutes=5))["sent"] == 2
        assert {tuple(c.args[3]) for c in send.call_args_list} == {("a@example.com",), ("b@example.com",)}
        assert Balances.notify_low_balances(NOW + timedelta(hours=1))["sent"] == 0
        assert Balances.notify_low_balances(NOW + timedelta(hours=25))["sent"] == 2
        Balances.recharge("a", "1000", "restore", "ops")
        Balances.notify_low_balances(NOW + timedelta(hours=26))
        assert Account.objects.get(code="a").last_alert_at is None


def test_disabled_email_keeps_accounting_active_and_claim_prevents_duplicate_delivery():
    a = account(balance="1")
    add_task("t", "300")
    Balances.settle(NOW)
    a.refresh_from_db()
    assert a.balance == -299
    a.enabled = False
    a.save()
    with patch('django.core.mail.send_mail') as send:
        Balances.notify_low_balances(NOW)
        send.assert_not_called()
    a.enabled, a.alert_claimed_at = True, NOW
    a.save()
    with patch('django.core.mail.send_mail') as send:
        Balances.notify_low_balances(NOW + timedelta(minutes=1))
        send.assert_not_called()


def test_pagination_and_provider_isolation():
    account(); account("b")
    for i in range(3):
        add_task(f"t{i}", "2")
    add_task("other", "7", code="b")
    Balances.settle(NOW)
    details = Balances.details("a", offset=1, limit=1)
    assert details["total"] == 3 and len(details["items"]) == 1
    assert sum(m["call_count"] for m in details["models"]) == 3
    assert Balances.details("a", "transactions")["total"] == 3


def test_stale_balance_calibration_cannot_overwrite_concurrent_recharge():
    account()
    Balances.recharge("a", "100", "concurrent", "ops")
    with pytest.raises(BusinessException):
        Balances.upsert("a", {"balance": "900", "expected_balance": "1000"}, "ops")
    assert Account.objects.get(code="a").balance == 1100
    assert Movement.objects.filter(kind="adjustment").count() == 0


def test_env_default_recipient_is_used_and_supplier_override_takes_priority():
    from django.test import override_settings
    a = account(balance="1")
    a.alert_email = ""
    a.save()
    add_task("default-recipient-history", "300")
    Balances.settle(NOW)
    with override_settings(PROVIDER_BALANCE_ALERT_EMAIL="default@example.com", EMAIL_HOST="smtp.example.com", DEFAULT_FROM_EMAIL="sender@example.com"):
        assert Balances.snapshot(NOW)["providers"][0]["alert_email"] == "default@example.com"
        with patch('django.core.mail.send_mail', return_value=1) as send:
            assert Balances.notify_low_balances(NOW)["sent"] == 1
            assert send.call_args.args[2:4] == ("sender@example.com", ["default@example.com"])
        a.refresh_from_db()
        a.alert_email = "supplier@example.com"
        a.save()
        assert Balances.snapshot(NOW)["providers"][0]["alert_email"] == "supplier@example.com"


def test_custom_name_defaults_to_catalog_and_survives_settings_sync_and_recharge():
    provider()
    initial = Balances.upsert("a", {"balance": "1000"}, "ops")
    assert initial["name"] == "供应商a"
    edited = Balances.upsert("a", {"name": "  A供应商 · 运营账户  "}, "ops")
    assert edited["name"] == "A供应商 · 运营账户"
    Balances.upsert("a", {"alert_email": "ops@example.com"}, "ops")
    Balances.recharge("a", "100", "name-test", "ops")
    Balances.settle(NOW)
    assert Balances.snapshot(NOW)["providers"][0]["name"] == "A供应商 · 运营账户"
    assert service.AiProvider.objects.get(code="a").name == "供应商a"
    assert Account.objects.get(code="a").balance == 1100
    for invalid in ("", "   ", "名" * 101):
        with pytest.raises(BusinessException):
            Balances.upsert("a", {"name": invalid, "balance": "1"}, "ops")
    assert Account.objects.get(code="a").balance == 1100


def test_unconfigured_supplier_records_usage_and_unused_catalog_models_without_debit():
    p = provider()
    service.AiModel.objects.create(provider=p, code="unused", name="暂无调用模型", model_type="video",
                                  pricing_config={"currency": "CNY", "settlement_rule": {"strategy": "fixed", "price": "0.25"}})
    add_task("unconfigured", "2.123456")
    report = Balances.settle(NOW)
    Balances.settle(NOW)
    assert Account.objects.count() == 0 and Movement.objects.count() == 0
    assert Call.objects.get().debited_cny == 0
    row = report["providers"][0]
    assert row["configured"] is False and row["activity"]["success_rate"] == 100
    assert Decimal(row["cost_30d"]) == Decimal("2.123456")
    assert Balances.details("a")["total"] == 1
    unused = next(m for m in report["models"] if m["model_code"] == "unused")
    assert unused["success_rate"] is None and unused["call_count"] == 0
    assert unused["pricing"]["prices"] == [{"label": "每次", "amount": "0.250000"}]
    # Establishing today's remaining balance must not retroactively charge recorded history.
    with patch.object(service.timezone, "now", return_value=NOW):
        Balances.upsert("a", {"balance": "1000"})
    add_task("new", "3", created=NOW + timedelta(minutes=1), updated=NOW + timedelta(minutes=1))
    Balances.settle(NOW + timedelta(minutes=2))
    assert Account.objects.get().balance == Decimal("997")
    assert Call.objects.get(task_id="unconfigured").debited_cny == 0


def test_success_rate_separates_delivery_failure_from_charged_cost_and_cancellations():
    account()
    for status in ("success", "SUCCESS", "completed", "failed", "error", "processing", "cancelled", "canceled"):
        add_task(status, "2", status=status, settled=status in {"success", "SUCCESS", "completed", "failed"})
    report = Balances.settle(NOW)
    stats = report["summary"]
    assert stats["call_count"] == 8 and stats["success_count"] == 3 and stats["failed_count"] == 2
    assert stats["cancelled_count"] == 2 and stats["pending_count"] == 1
    assert stats["success_rate"] == 60.0
    assert Decimal(stats["total_cost_cny"]) == 8  # One charged failed delivery remains a failure.
    assert report["providers"][0]["activity"]["success_rate"] == 60
    failed = next(m for m in report["models"] if m["model_code"] == "a-failed")
    assert failed["success_rate"] == 0 and Decimal(failed["total_cost_cny"]) == 2


def test_daily_statistics_use_shanghai_midnight_fill_zero_days_and_exclude_future():
    account()
    _, midnight = usage_window(NOW)
    add_task("yesterday", "4", created=midnight - timedelta(seconds=1))
    add_task("today", "2", created=midnight)
    add_task("future", "999", created=NOW + timedelta(seconds=1))
    # First day of the alert window is not in the 30 calendar dates including today.
    add_task("alert-only", "10", created=midnight - timedelta(days=30))
    report = Balances.settle(NOW)
    assert len(report["daily"]) == 30
    assert report["daily"][-1]["day"] == "2026-12-02"
    assert Decimal(report["daily"][-1]["total_cost_cny"]) == 2
    assert Decimal(report["daily"][-2]["total_cost_cny"]) == 4
    assert report["daily"][0]["call_count"] == 0 and report["daily"][0]["success_rate"] is None
    assert report["summary"]["call_count"] == 2
    assert Decimal(report["providers"][0]["today_cost_cny"]) == 2
    assert Decimal(report["providers"][0]["cost_30d"]) == 14


def test_reroute_to_unconfigured_supplier_refunds_old_account_and_keeps_unknown_cost_visible():
    account()
    provider("b")
    add_task("rerouted", "7")
    Balances.settle(NOW)
    assert Account.objects.get().balance == 993
    with connections["default"].cursor() as cursor:
        cursor.execute("UPDATE generate_tasks SET result_summary=%s WHERE task_id=%s",
                       [json.dumps({"provider_name": "b", "model": "upstream-b"}), "rerouted"])
    report = Balances.settle(NOW)
    assert Account.objects.get().balance == 1000
    call = Call.objects.get()
    assert call.provider_code == "b" and call.debited_cny == 0 and call.cost_cny is None
    b = next(p for p in report["providers"] if p["code"] == "b")
    assert b["missing_cost_tasks"] == 1 and b["activity"]["success_count"] == 1
    Balances.settle(NOW)
    assert Movement.objects.count() == 2


def test_catalog_rename_does_not_split_model_statistics_and_pricing_is_not_used_to_reprice():
    account()
    add_task("one", "3")
    Balances.settle(NOW)
    model = service.AiModel.objects.get()
    model.name = "修改后的名字"
    model.pricing_config = {"currency": "USD", "api_key": "do-not-publish", "settlement_rule": {
        "strategy": "video_duration", "price_per_second": {"720p": "0.05", "1080p": "0.1"},
        "api_key": "do-not-publish"}}
    model.save()
    row = Balances.snapshot(NOW)["models"][0]
    assert row["model_name"] == "修改后的名字" and row["call_count"] == 1
    assert Decimal(row["total_cost_cny"]) == 3
    assert row["pricing"]["currency"] == "USD"
    assert "do-not-publish" not in json.dumps(row)
    Balances.settle(NOW)
    assert Account.objects.get().balance == 997


def test_upstream_alias_uses_configured_model_but_fallback_keeps_actual_model():
    task = dict(status="success", model__code="platform-image-edit", model__provider__code="a",
                pricing_snapshot={"provider": {"code": "a"}}, result_summary={"provider_name": "a", "model": "image-2"})
    assert task_cost(task)["model_code"] == "platform-image-edit"
    task["result_summary"]["provider_name"] = "b"
    assert task_cost(task)["model_code"] == "image-2"
