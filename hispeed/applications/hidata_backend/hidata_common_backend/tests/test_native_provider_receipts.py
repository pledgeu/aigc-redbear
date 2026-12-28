"""Native routes, the internal AIEND bridge and real disposable billing rows."""
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
import pytest
import requests

from applications.hidata_aiend.src.controller import provider_job_controller
from applications.hidata_aiend.src.utils.exception import (
    BusinessException, business_exception_handler, request_validation_exception_handler,
)
from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import aiend_client, AiendClientError
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import (
    ProviderSubmissionUnknown, advance_provider_job, advance_synchronous_result,
)
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_billing_core import (
    make_poll_due, prepare_accepted_task, state,
)


NATIVE = {"route": {"open_published_route": True, "provider_code": "wavespeed"}}
PAID = "original-paid-id"


@pytest.fixture
def bridge(monkeypatch):
    for prefix in ("", "DEV_"):
        monkeypatch.setenv(prefix + "AIEND_INTERNAL_SERVICE_SECRET", "fixture-only")
    app = FastAPI()
    app.include_router(provider_job_controller.provider_job_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    handler = Mock()
    monkeypatch.setattr(provider_job_controller.image_factory, "get_model", lambda _: (handler, None))
    bodies = []
    with TestClient(app) as client:
        def post(url, *, json, headers, timeout, allow_redirects, proxies):
            assert url.endswith("/internal/provider-jobs") and not allow_redirects
            response = client.post("/internal/provider-jobs", json=json, headers=headers)
            bodies.append(response.json())
            return SimpleNamespace(ok=response.is_success, status_code=response.status_code, json=response.json)
        monkeypatch.setattr(requests, "post", post)
        yield handler, bodies


@pytest.mark.parametrize("reported", ["failed", "completed"])
def test_only_bound_failure_can_release_ledger_hold(environment, monkeypatch, bridge, reported):
    task = prepare_accepted_task(environment, monkeypatch, elapsed=10)
    handler, bodies = bridge
    monkeypatch.setattr(service.celery_client, "publish_generation_task", Mock())
    evidence = terminal_provider_error(
        provider_task_id=PAID, provider_status=reported,
        provider_error_code="INVALID_PROVIDER_OUTPUT" if reported == "completed" else "content",
        provider_error_message="untrusted upstream response",
    )
    errors = [
        BusinessException("request validation failed", 422),
        BusinessException("wrong job", 422, provider_error={**evidence, "provider_task_id": "another"}),
        BusinessException("unverified", 422, provider_error={**evidence, "terminal": "true"}),
        BusinessException("unconfirmed", 422, provider_error={**evidence, "provider_reported_status": "unknown",
                                                              "provider_error_code": "timeout"}),
        BusinessException("task outcome", 422, provider_error=evidence),
    ]
    handler.poll_job.side_effect = errors
    initial = state(environment)
    for _ in errors[:-1]:
        service.GenerateService.execute_task(task.pk)
        task.refresh_from_db()
        assert task.status == "pending" and task.provider_task_id == PAID
        assert task.result_summary["_provider_job"]["phase"] == "polling"
        assert state(environment) == initial
        make_poll_due(task)
    service.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert bodies[-1]["data"] == {
        "task_outcome": "unusable" if reported == "completed" else "failed", "provider_task_id": PAID,
    }
    assert "untrusted upstream response" not in str(bodies)
    if reported == "completed":
        assert task.result_summary["_provider_job"]["reconciliation_manual_required"] is True
        assert state(environment) == initial and task.provider_task_id == PAID
    else:
        assert task.status == "failed" and state(environment)[:2] == (50, 0)
    final = state(environment)
    service.GenerateService.execute_task(task.pk)
    assert state(environment) == final
    assert [call.args[0] for call in handler.poll_job.call_args_list] == [PAID] * len(errors)
    handler.submit_job.assert_not_called()


@pytest.mark.parametrize("status,details,rejected,is_refusal", [
    (422, {}, False, False),
    (422, {}, True, True),
    (422, {"submission_has_task_id": True}, True, False),
    (422, {"submission_uncertain": True}, True, False),
    (422, {"phase": "provider_submit", "submission_has_task_id": False, "upstream_http_status": 400}, False, True),
    (422, {"phase": "provider_submit", "submission_has_task_id": False, "upstream_http_status": 409}, True, False),
    (400, {"output": {"task_id": "accepted"}}, True, False),
    (400, {"task": {"id": "accepted"}}, True, False),
    (429, {"data": [{"id": "accepted"}]}, True, False),
    (400, {"upstream_http_status": 500}, True, False),
    (402, {"upstream_http_status": 504}, False, False),
    (429, {}, False, True),
    (503, {"upstream_http_status": 503}, True, False),
])
def test_submit_evidence_beats_status_or_failover_hint(bridge, status, details, rejected, is_refusal):
    handler, _ = bridge
    handler.submit_job.side_effect = BusinessException("fixture", status, provider_error=details,
                                                       submission_rejected=rejected)
    writes = []
    def advance(saved):
        return advance_provider_job(
            family="image", model="wavespeed/fixture", payload={"prompt": "proof"},
            saved=saved, call=aiend_client.provider_job, persist=lambda job, **_: writes.append(job),
        )
    if is_refusal:
        with pytest.raises(AiendClientError) as error:
            advance(NATIVE)
        assert error.value.status_code == status
    else:
        with pytest.raises(ProviderSubmissionUnknown):
            advance(NATIVE)
        assert writes[-1]["phase"] == "unknown"
        with pytest.raises(ProviderSubmissionUnknown):
            advance({**NATIVE, **writes[-1]})
    handler.submit_job.assert_called_once()


def test_payload_validation_precedes_paid_call(bridge):
    handler, _ = bridge
    with pytest.raises(AiendClientError) as caught:
        aiend_client.provider_job({"family": "image", "action": "submit", "model": "wavespeed/fixture",
                                   "payload": {"prompt": []}})
    assert caught.value.status_code == 422 and caught.value.submission_rejected
    handler.submit_job.assert_not_called()


@pytest.mark.parametrize("provider", ["azure_openai", "tencent_tokenhub"])
def test_inline_receipt_has_no_id_only_window_and_never_polls(provider):
    handler = Mock(return_value={"state": "completed", "provider_task_id": "inline",
                                 "result": {"images": [{"url": "https://example.test/generated.png"}]}})
    writes = []

    def advance(saved):
        return advance_provider_job(family="image", model=provider + "/fixture", payload={},
            saved=saved, call=handler, persist=lambda job, **_: writes.append(job))

    result = advance(NATIVE)
    assert [row["phase"] for row in writes] == ["submitting", "completed"]
    assert result == advance({**NATIVE, **writes[-1]})
    with pytest.raises(ProviderSubmissionUnknown) as caught:
        advance({**NATIVE, "phase": "polling", "provider_task_id": "inline"})
    assert caught.value.job["reconciliation_manual_required"] is True
    handler.assert_called_once()


@pytest.mark.parametrize("status", [422, 502, 504])
def test_native_synchronous_ambiguity_forbids_replay(status):
    call = Mock(side_effect=AiendClientError("unverified", "AIEND_ERROR", status, failover_allowed=True))
    with pytest.raises(ProviderSubmissionUnknown) as error:
        advance_synchronous_result(saved=NATIVE, call=call, persist=Mock())
    with pytest.raises(ProviderSubmissionUnknown):
        advance_synchronous_result(saved={**NATIVE, **error.value.job}, call=call, persist=Mock())
    call.assert_called_once()


@pytest.mark.parametrize("identifier", [None, " ", True, 23, "id/other", "id?other", "x" * 256])
def test_unusable_submission_ids_never_authorize_another_post(identifier):
    call = Mock(return_value={"provider_task_id": identifier, "state": "submitted"})
    with pytest.raises(ProviderSubmissionUnknown):
        advance_provider_job(family="image", model="wavespeed/fixture", saved=NATIVE, payload={},
                             call=call, persist=Mock())
    call.assert_called_once()
