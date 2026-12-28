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


def _media_job(category="video", attachments=None, **params):
    request = SimpleNamespace(action="submit", client_request_id="GT1",
        connection=SimpleNamespace(upstream_model="test", catalog={"category": category, "kind": category}),
        payload={"model_id": "test", "modality": category, "client_request_id": "GT1", "params": params})
    if attachments is not None:
        request.payload["attachments"] = attachments
    submitted = runtime.runtime_job(request, lambda *_: {"task_id": "job-1"}).data
    assert submitted["provider_task_id"] == "job-1"
    request.action, request.provider_task_id, request.payload = "poll", "job-1", {}
    request.provider_state = submitted["provider_state"]
    return request


def _receipt(request, **changes):
    kind = request.connection.catalog["kind"]
    task = {"id": "job-1", "is_final": True, "status": "completed",
            "result": {kind + "s": [{"url": "https://output.example/test"}]},
            "billing": {"actual_cost_credits": "0.05"}, **changes}
    return runtime.runtime_job(request, lambda *_: task).data


@pytest.mark.parametrize("field", ["images", "videos", "audios"])
def test_reference_counts_are_checked_on_completion_without_storing_urls(field):
    request = _media_job(**{field: ["private-url-1", "private-url-2"]})
    assert "private-url" not in str(request.provider_state)
    progress = _receipt(request, is_final=False, status="processing",
                        reference_media={field: {"received": 2, "accepted": 0}})
    assert progress["state"] == "processing"
    request.provider_state = progress.get("provider_state", request.provider_state)
    for counts in ({"received": 2, "accepted": 1}, {"received": 1, "accepted": 1},
                   {"accepted": 0}, {"received": 3}, {"accepted": True}, {"received": "2"},
                   {"rejected": 1}, {"dropped": 1}):
        with pytest.raises(BusinessException) as error:
            _receipt(request, reference_media={field: counts})
        assert error.value.status_code == 502 and not error.value.submission_rejected
    with pytest.raises(BusinessException) as error:
        _receipt(request, **{"request_ref_" + field: 1})
    assert error.value.status_code == 502
    result = _receipt(request, reference_media={field: {"received": 2, "accepted": 2, "rejected": 0}},
                      **{"request_ref_" + field: 2})
    assert result["state"] == "completed"


@pytest.mark.parametrize("category", ["video", "image"])
@pytest.mark.parametrize("count", [1, 2])
def test_image_counts_can_be_reported_without_reference_media(category, count):
    images = ["private"] * count
    request = _media_job(category, images=images, attachments=images if category == "image" else None)
    with pytest.raises(BusinessException) as error:
        _receipt(request, request_ref_images=count-1)
    assert error.value.status_code == 502
    assert _receipt(request, request_ref_images=count, reference_media={})["state"] == "completed"
    assert _receipt(request)["state"] == "completed"
    request.provider_state = {}  # Accepted before reference counts were checkpointed.
    assert _receipt(request, request_ref_images=count)["state"] == "completed"


def test_legacy_image_envelope_and_partial_mixed_reference_receipts():
    image = _media_job("image", attachments=["private"])
    assert image.provider_state == {"reference_counts": {"images": 1}}
    request = _media_job(images=["private"], videos=["private"], audios=["private", "private"])
    partial = {"videos": {"accepted": 1}, "audios": {"received": 2}}
    assert _receipt(request, reference_media=partial, request_ref_images=1,
                    delivery_provenance={"client_request_id": "GT1"})["state"] == "completed"
    partial["audios"]["accepted"] = 1
    with pytest.raises(BusinessException) as error:
        _receipt(request, reference_media=partial)
    assert error.value.status_code == 502


@pytest.mark.parametrize("invalid", [False, True, "1", -1, 51, 1.0, []])
def test_bad_reference_counts_are_unverified_even_without_a_checkpoint(invalid):
    request = _media_job()
    with pytest.raises(BusinessException) as error:
        _receipt(request, reference_media={"videos": {"received": invalid}})
    assert error.value.status_code == 502
    request.provider_state = {"reference_counts": {"images": invalid}}
    with pytest.raises(BusinessException) as error:
        _receipt(request)
    assert error.value.status_code == 502


@pytest.mark.parametrize("changes", [
    {"task_id": "job-1", "id": "other"},
    {"delivery_provenance": {"client_request_id": "GT2"}},
    {"status": "failed", "failure_definitive": True, "delivery_provenance": {"client_request_id": "GT2"}},
    {"request_video_mode": "text-to-video"},
    {"status": "failed", "failure_definitive": False},
    {"status": "unknown"},
])
def test_contradictory_reference_receipt_neither_completes_nor_refunds(changes):
    request = _media_job(images=["private"], mode="first-frame")
    with pytest.raises(BusinessException) as error:
        _receipt(request, **changes)
    assert error.value.status_code == 502 and not error.value.submission_rejected


def test_confirmed_failure_takes_precedence_over_rejected_material():
    request = _media_job(videos=["private"])
    with pytest.raises(BusinessException) as error:
        _receipt(request, status="failed", failure_definitive=True,
                 reference_media={"videos": {"received": 1, "accepted": 0}})
    assert error.value.status_code == 422
