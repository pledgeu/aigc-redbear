"""Supplier receipt validation keeps ambiguous paid requests non-retryable."""
from types import SimpleNamespace

import pytest

from applications.hidata_aiend.src.controller import open_runtime_controller as runtime
from applications.hidata_aiend.src.utils.exception import BusinessException


def _sync_request(category="embedding"):
    return SimpleNamespace(connection=SimpleNamespace(upstream_model="test-vector", prompt_field="prompt",
        catalog={"category": category}), action="submit", client_request_id="hispeed-business-one",
        payload={"model_id": "test-vector", "modality": category, "client_request_id": "hispeed-business-one",
                 "params": {"prompt": "hello"}})


@pytest.mark.parametrize("category", ["embedding", "rerank"])
@pytest.mark.parametrize("cost", ["0", "0.00001"])
def test_sync_receipt_retains_exact_zero_and_original_amount_and_idempotency(category, cost):
    calls = []
    def call(conn, method, path, payload, **options):
        calls.append(options)
        return {"data": [], "usage": {"cost_currency": "CNY", "cost_rmb": cost}}
    result = runtime.runtime_job(_sync_request(category), call).data
    assert result["result"]["usage"]["provider_cost_cny"] == cost
    assert calls == [{"idempotency_key": "hispeed-business-one"}]


@pytest.mark.parametrize("usage", [None, [], {}, {"cost_currency": "USD", "cost_rmb": "0.01"},
    *[{"cost_currency": "CNY", "cost_rmb": value} for value in [None, True, "NaN", "Infinity", "-0.01"]]])
def test_sync_invalid_receipt_is_unknown_paid_result_not_explicit_rejection(usage):
    with pytest.raises(BusinessException) as error:
        runtime.runtime_job(_sync_request(), lambda *args, **kwargs: {"usage": usage})
    assert error.value.status_code == 502
    assert error.value.submission_rejected is False


@pytest.mark.parametrize("billing", [None, [], {}, *[{"actual_cost_credits": value}
    for value in [None, True, "NaN", "Infinity", "-0.01"]]])
def test_async_invalid_receipt_is_pending_verification(billing):
    request = SimpleNamespace(action="poll", provider_task_id="paid-123", provider_state={},
        connection=SimpleNamespace(upstream_model="test-chat", catalog={"kind": "text", "category": "chat"}))
    task = {"id": "paid-123", "is_final": True, "status": "completed", "result": "answer", "billing": billing}
    with pytest.raises(BusinessException) as error:
        runtime.runtime_job(request, lambda *args: task)
    assert error.value.status_code == 502


def test_async_explicit_zero_receipt_is_a_valid_completed_result():
    request = SimpleNamespace(action="poll", provider_task_id="paid-zero", provider_state={},
        connection=SimpleNamespace(upstream_model="test-chat", catalog={"kind": "text", "category": "chat"}))
    task = {"id": "paid-zero", "is_final": True, "status": "completed", "result": "answer",
            "billing": {"actual_cost_credits": "0"}}
    result = runtime.runtime_job(request, lambda *args: task).data
    assert result["state"] == "completed" and result["result"]["usage"]["provider_cost_cny"] == "0"


@pytest.mark.parametrize("changes", [{"status": "needs_review"}, {"status": "completed", "error": "inconsistent"}])
def test_unrecognized_or_conflicting_final_response_is_not_refund_evidence(changes):
    request = SimpleNamespace(action="poll", provider_task_id="paid-123", provider_state={},
        connection=SimpleNamespace(upstream_model="test-chat", catalog={"kind": "text", "category": "chat"}))
    task = {"id": "paid-123", "is_final": True, "result": "answer", "billing": {"actual_cost_credits": "0.01"}, **changes}
    with pytest.raises(BusinessException) as error:
        runtime.runtime_job(request, lambda *args: task)
    assert error.value.status_code == 502


@pytest.mark.parametrize("channels", [None, [], [None], [{"is_active": True}],
    [{"is_active": True, "user_price_per_million_input_rmb": "NaN"}],
    [{"is_active": True, "user_price_per_million_input_rmb": "1e999999999"}],
    [{"is_active": True, "user_price_per_million_input_rmb": "0.1"}, {"is_active": True}]])
def test_vector_estimate_rejects_missing_or_invalid_active_tariffs(monkeypatch, channels):
    request = _sync_request()
    request.connection.protocol = "token6688_runtime_v1"
    monkeypatch.setattr(runtime, "_request", lambda *args: {"channel_groups": channels})
    with pytest.raises(BusinessException) as error:
        runtime.estimate(request)
    assert error.value.status_code == 503
