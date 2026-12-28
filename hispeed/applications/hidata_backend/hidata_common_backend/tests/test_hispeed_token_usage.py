"""Settlement snapshots are the source of usage. Text retention is independent."""
from datetime import date, timedelta
import json

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_chat import (
    chat_env, environment, request_body, tick,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.service import hispeed_token_usage as usage
from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service, open_platform_service
from applications.hidata_backend.shared.providers import dreamkey


@pytest.mark.parametrize("invalid", [False, True, -1, 1.0, "12", [], {}, 2**63])
def test_malformed_totals_are_never_coerced(invalid):
    with pytest.raises(ValueError):
        usage._total({"total_tokens": invalid}, "chat")


@pytest.mark.parametrize("value", [None, False, "NaN", "-Infinity", "1e9999", "-1", "0.1_2x", 1.2])
def test_costs_fail_closed(value):
    assert usage._cost(value) is None


def test_no_guess_from_quote_or_token_parts():
    assert usage._total({"prompt_tokens": 1, "completion_tokens": 5}, "chat") is None
    assert usage._total({"total_tokens": 0}, "video") is None
    with pytest.raises(ValueError):
        usage._total({"prompt_tokens": 1, "completion_tokens": 5, "total_tokens": 8}, "chat")


def test_new_chat_receipt_survives_text_removal_and_old_text_read_is_scoped(chat_env):
    _, key, calls, _ = chat_env
    caller = open_platform_service.authenticate(key["secret"])
    for _ in range(2):
        open_chat_service.create(caller, open_chat_service.ChatRequest(**request_body()), "usage-report-chat")
    task = GenerateTask.objects.get()
    tick(task)
    assert task.status == "success" and len(calls) == 1
    settlement = task.pricing_snapshot["settlement_result"]
    receipt = settlement["usage"]["usage"]
    assert receipt == {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6,
                       "provider_cost_cny": "0.006", "generation_calls": 1}
    start, end = task.finished_at, task.finished_at + timedelta(seconds=1)
    with CaptureQueriesContext(connection) as queries:
        first = usage._read(start, end, None)
    assert len(queries) == 1 and "generate_task_outputs" not in queries[0]["sql"]
    group = first["models"]["chat-fixture"]
    assert not first["issue_counts"]
    assert group["known_tokens"] == 6 and group["metered_tasks"] == 1 and group["charged_points"] == 1
    assert group["receipted_cost_cny"] == "0.006" and group["legacy_text_receipts"] == 0
    assert usage._read(start, end, caller.user_id + 1)["models"] == {}
    for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
        del receipt[name]
    task.save(update_fields=["pricing_snapshot"])
    legacy = usage._read(start, end, caller.user_id)
    assert legacy["models"]["chat-fixture"] == {**group, "legacy_text_receipts": 1}
    assert "Hello" not in str(legacy) and key["secret"] not in str(legacy)
    output = GenerateTaskOutput.objects.get()
    data = json.loads(output.content)
    data["id"] = "chatcmpl-another-task"
    GenerateTaskOutput.objects.filter(pk=output.pk).update(content=json.dumps(data))
    assert usage._read(start, end, None)["issue_counts"] == {"missing_expected_tokens": 1}
    GenerateTaskOutput.objects.all().delete()
    assert usage._read(start, end, None)["models"]["chat-fixture"]["known_tokens"] is None
    receipt.update(total_tokens=6, prompt_tokens=4, completion_tokens=2)
    task.save(update_fields=["pricing_snapshot"])
    assert usage._read(start, end, None) == first


def test_partial_receipts_and_manual_settlement_are_separate(environment):
    app = open_platform_service.OpenApplication.objects.create(owner=environment.user, name="test")
    now = timezone.now()

    def create(model, status, receipt, **changes):
        settlement = {"usage": {"usage": receipt}, "cost_source": "supplier_receipt",
                      "provider_cost_cny": "0.2", **changes}
        task = GenerateTask.objects.create(user=environment.user, task_id=str(GenerateTask.objects.count()),
            task_type="text_to_video", status=status, cost_point=5, finished_at=now,
            error_code="CHAT_INTERRUPTED_BILLED" if status == "failed" else None,
            pricing_snapshot={"settlement_result": settlement})
        usage.OpenGeneration.objects.create(task=task, application=app, public_model=model,
                                             idempotency_digest=task.task_id)

    create(dreamkey.CODE, "success", {"provider_cost_cny": "0.2", "total_tokens": 8000})
    create(dreamkey.MODEL_ID, "success", {"provider_cost_cny": "0.25", "total_tokens": True})
    create(dreamkey.MODEL_ID, "success", {"provider_cost_cny": "0.2"})
    create("image", "success", {}, cost_source="published_rule")
    create("chat", "failed", {}, cost_source="manual_supplier_receipt", reconciliation_receipt_id="private")
    create("image", "cancelled", {"total_tokens": 999})
    actual = usage._read(now, now + timedelta(seconds=1), None)
    seed = actual["models"][dreamkey.MODEL_ID]
    assert seed["settled_tasks"] == 3 and seed["charged_points"] == 15
    assert seed["known_tokens"] == 8000 and seed["invalid_tokens"] == seed["missing_tokens"] == 1
    assert seed["receipted_cost_cny"] == "0.4" and seed["unverified_costs"] == 1
    assert actual["models"]["image"]["rule_cost_cny"] == "0.2"
    assert actual["models"]["image"]["known_tokens"] is None
    assert actual["models"]["chat"]["manual_tasks"] == 1
    assert actual["models"]["chat"]["receipted_cost_cny"] == "0.2"
    assert "private" not in str(actual)
    assert actual["issue_counts"] == {"missing_expected_tokens": 1, "invalid_tokens": 1, "unverified_costs": 1}


def test_reject_invalid_account_before_database_access():
    with pytest.raises(ValueError):
        usage.report(date.today(), account_id=0)
