"""A submission reuses its own validated quote without caching across requests."""
import time

import pytest
from django.db import connection

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import supplier_runtime, import_supplier
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service as runtime


@pytest.mark.parametrize("supplier_delay", [0, 0.08])
def test_one_submission_estimates_once_inside_the_existing_transaction(supplier_runtime, monkeypatch, supplier_delay):
    env, manager, calls, _ = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "single-prepare")
    original = runtime.aiend_client.open_media
    estimated = []
    def delayed(action, payload):
        if action == "estimate":
            estimated.append(connection.in_atomic_block)
            time.sleep(supplier_delay)
        return original(action, payload)
    monkeypatch.setattr(runtime.aiend_client, "open_media", delayed)
    started = time.perf_counter()
    result = env.external.post("/api/open/v1/generations", headers={**auth(key), "Idempotency-Key": "single-prepare"},
        json={"model": "test-image", "prompt": "hello", "max_points": 5})
    elapsed = time.perf_counter()-started
    print(f"submission_measurement supplier_delay_ms={supplier_delay*1000:.0f} estimate_count={len(estimated)} injected_wait_ms={len(estimated)*supplier_delay*1000:.0f} response_ms={elapsed*1000:.2f}")
    assert result.status_code == 202, result.text
    assert estimated == [True]
    assert len([call for call in calls if call[1] == "/v1/pricing-estimate"]) == 1
    assert not any(call[1] == "/api/v1/model-runtime/invoke" for call in calls)
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 5)
    task = GenerateTask.objects.get()
    assert task.pricing_snapshot["locked_quote"]["quoted_point"] == 5
    assert task.pricing_snapshot["locked_quote"]["recalculated_point_at_create"] == 5
    assert PointTransaction.objects.count() == OpenGeneration.objects.count() == 1


def test_fresh_submission_requotes_price_rise_and_rejects_without_partial_reservation(supplier_runtime):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "fresh-prices")
    headers = {**auth(key), "Idempotency-Key": "price-rises-before-submit"}
    body = {"model": "test-image", "prompt": "hello", "max_points": 5}
    quote = env.external.post("/api/open/v1/quotes", headers=headers, json=body)
    assert quote.json()["quoted_points"] == 5
    state["price"] = "0.04"
    rejected = env.external.post("/api/open/v1/generations", headers=headers, json=body)
    assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "budget_exceeded"
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert not GenerateTask.objects.exists() and not OpenGeneration.objects.exists() and not PointTransaction.objects.exists()
    assert len([call for call in calls if call[1] == "/v1/pricing-estimate"]) == 2
    assert not env.sent
    accepted = env.external.post("/api/open/v1/generations", headers=headers, json={**body, "max_points": 6})
    assert accepted.status_code == 202 and accepted.json()["quoted_points"] == 6
    assert len([call for call in calls if call[1] == "/v1/pricing-estimate"]) == 3


def test_accepted_idempotent_replay_never_requotes_or_refreezes(supplier_runtime):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "replay")
    headers = {**auth(key), "Idempotency-Key": "same-accepted-submission"}
    body = {"model": "test-image", "prompt": "hello", "max_points": 5}
    first = env.external.post("/api/open/v1/generations", headers=headers, json=body)
    assert first.status_code == 202
    count = len(calls)
    state["price"] = "0.99"
    replay = env.external.post("/api/open/v1/generations", headers=headers, json=body)
    assert replay.status_code == 202 and replay.json()["task_id"] == first.json()["task_id"]
    assert len(calls) == count
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 5)
    assert PointTransaction.objects.count() == GenerateTask.objects.count() == len(env.sent) == 1


def test_invalid_input_rejected_before_supplier_estimate_or_reservation(supplier_runtime):
    env, manager, calls, _ = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "invalid-input")
    count = len(calls)
    result = env.external.post("/api/open/v1/generations", headers=auth(key), json={
        "model": "test-image", "prompt": "hello", "input_files": [{"file_id": 999999, "role": "reference_image"}]})
    assert result.status_code in {404, 422}
    assert len(calls) == count
    assert not GenerateTask.objects.exists() and not OpenGeneration.objects.exists() and not PointTransaction.objects.exists()


@pytest.mark.parametrize("status, job, provider_id, expected", [
    ("pending", {}, None, "queued"),
    ("pending", {"phase": "submitting"}, None, "queued"),
    ("pending", {"phase": "polling", "provider_task_id": "paid-one"}, None, "running"),
    ("pending", {"phase": "completed", "result": {}}, None, "running"),
    ("pending", {}, "paid-one", "running"),
    ("pending", {"phase": "unknown", "reconciliation_required": True, "reconciliation_manual_required": True}, None, "queued"),
    ("processing", {}, None, "running"),
    ("success", {}, "paid-one", "succeeded"),
    ("failed", {}, "paid-one", "failed"),
    ("cancelled", {}, None, "cancelled"),
])
def test_public_status_distinguishes_provider_execution_from_pending_poll_schedule(environment, status, job, provider_id, expected):
    env = environment
    _, key = make_app(env, "public-state")
    created = env.external.post("/api/open/v1/generations", headers=auth(key), json={"model": "image-v1", "prompt": "hello"})
    task = GenerateTask.objects.get()
    GenerateTask.objects.filter(pk=task.id).update(status=status, result_summary={"_provider_job": job}, provider_task_id=provider_id)
    result = env.external.get(created.json()["status_url"], headers=auth(key))
    assert result.status_code == 200
    assert result.json()["status"] == expected
    assert result.json()["reconciliation_manual_required"] is bool(job.get("reconciliation_manual_required"))
    task.refresh_from_db()
    assert task.status == status


@pytest.mark.parametrize("tamper", ["user", "request", "signature"])
def test_private_preparation_binding_and_signed_quote_are_still_required(environment, monkeypatch, tamper):
    from dataclasses import replace
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    env = environment
    _, key = make_app(env, "bound-preparation")
    original = GenerateService._quote_prepared_request
    def incorrect(*args, **kwargs):
        quote, prepared = original(*args, **kwargs)
        if tamper == "signature":
            quote = quote.model_copy(update={"quote_token": "invalid-signed-token"})
        else:
            prepared = replace(prepared, **({"user_id": prepared.user_id+1} if tamper == "user" else {"request_hash": "0"*64}))
        return quote, prepared
    monkeypatch.setattr(GenerateService, "_quote_prepared_request", incorrect)
    def submit():
        return env.external.post("/api/open/v1/generations", headers=auth(key), json={"model": "image-v1", "prompt": "hello"})
    if tamper == "signature":
        assert submit().status_code == 422
    else:
        assert submit().status_code == 500
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert not PointTransaction.objects.exists() and not GenerateTask.objects.exists() and not OpenGeneration.objects.exists()
    assert not env.sent


def test_public_history_status_filters_match_pending_execution_display(environment):
    env = environment
    path, key = make_app(env, "status-filters")
    created = env.external.post("/api/open/v1/generations", headers=auth(key), json={"model": "image-v1", "prompt": "hello"})
    task = GenerateTask.objects.get()
    cases = [
        ("pending", {}, None, "queued"),
        ("pending", {"phase": "polling", "provider_task_id": "paid-one"}, None, "running"),
        ("pending", {"phase": "completed", "result": {}}, None, "running"),
        ("pending", {}, "paid-column", "running"),
        ("pending", {"phase": "completed", "result": "invalid-result"}, None, "queued"),
        ("pending", {"phase": "unknown", "reconciliation_required": True, "reconciliation_manual_required": True}, None, "queued"),
        ("processing", {}, None, "running"),
    ]
    for status, job, provider, expected in cases:
        GenerateTask.objects.filter(pk=task.pk).update(status=status, result_summary={"_provider_job": job}, provider_task_id=provider)
        for public_state in ("queued", "running"):
            result = env.client.get(path + "/generations", params={"status": public_state})
            assert result.status_code == 200, result.text
            data = result.json()
            assert data["total"] == int(public_state == expected)
            assert all(row["status"] == public_state for row in data["items"])
            assert len(data["items"]) == data["total"]
    assert env.external.get(created.json()["status_url"], headers=auth(key)).json()["status"] == "running"
