# ruff: noqa: E402
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from applications.hidata_backend.hidata_common_backend.src.service import model_access_service as policies


@pytest.fixture
def execution(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import model_route_runtime
    monkeypatch.setattr(model_route_runtime.redis_util, "ttl", lambda key: 0)
    monkeypatch.setattr(model_route_runtime.redis_util, "set_if_absent", lambda *args: True)
    monkeypatch.setattr(policies, "read_provider_policy", lambda family="seedance2.0": None)
    build_payload = service.GenerateService._build_aiend_payload
    fallback = policies.select_fallback_model
    models = [
        SimpleNamespace(code="gpt-image-2-image-edit", provider=SimpleNamespace(code="wavespeed")),
        SimpleNamespace(code="azure-gpt-image-2-image-edit", provider=SimpleNamespace(code="azure_openai")),
        SimpleNamespace(code="gpt-image-2-image-edit", provider=SimpleNamespace(code="apiyi")),
    ]
    task = SimpleNamespace(id=1, task_id="same-task", user_id=7, task_type="image_to_image",
                           model=models[0], result_summary={}, provider_task_id=None,
                           pricing_snapshot={"quoted": 10}, quoted_point=10, cost_point=10)
    monkeypatch.setattr(service, "close_old_connections", lambda: None)
    monkeypatch.setattr(service.connections, "close_all", lambda: None)
    monkeypatch.setattr(service.transaction, "atomic", nullcontext)
    mapper = service.GenerationMapper
    monkeypatch.setattr(mapper, "claim_task_for_execution",
                        lambda **kw: setattr(task, "started_at", kw["claim_started_at"]) or 1)
    monkeypatch.setattr(mapper, "get_task_by_id", lambda pk: task)
    monkeypatch.setattr(mapper, "lock_execution_claim", lambda *a: True)
    monkeypatch.setattr(mapper, "delete_task_outputs", lambda **kw: 0)
    writes = []

    def persist(pk, job, **kw):
        writes.append((deepcopy(job), kw))
        task.result_summary = {"_provider_job": deepcopy(job)}
        task.provider_task_id = job.get("provider_task_id")
        return 1

    monkeypatch.setattr(mapper, "save_provider_job", persist)
    monkeypatch.setattr(policies, "select_fallback_model", lambda user, code, tried:
                        next((model for model in models if model.provider.code not in tried), None))
    monkeypatch.setattr(service.GenerateService, "_build_aiend_payload", lambda task:
                        {"model": task.model.code, "prompt": "edit", "images": ["https://example.com/input.png"]})
    monkeypatch.setattr(service.GenerateService, "_save_aiend_outputs", lambda **kw: {"images": 1})
    monkeypatch.setattr(service.AssetService, "create_task_assets", lambda task: None)
    monkeypatch.setattr(service.PricingService, "calculate_settlement", lambda **kw:
                        SimpleNamespace(point=10, pricing_snapshot={"settlement_result": {}}))
    settle = Mock(return_value=10)
    monkeypatch.setattr(service.GenerateService, "_settle_points", settle)
    failed, success = Mock(), Mock(return_value=1)
    monkeypatch.setattr(service.GenerateService, "_mark_task_failed", failed)
    monkeypatch.setattr(service.GenerateService, "_cleanup_failed_outputs", lambda **kw: None)
    monkeypatch.setattr(mapper, "mark_task_success", success)
    publish = Mock(return_value="scheduled-poll")
    monkeypatch.setattr(service.celery_client, "publish_generation_task", publish)
    return SimpleNamespace(task=task, models=models, writes=writes, failed=failed,
                           success=success, settle=settle, build_payload=build_payload,
                           fallback=fallback, publish=publish)


def test_submitted_job_is_scheduled_without_waiting_for_recovery_scan(monkeypatch, execution):
    monkeypatch.setattr(service.aiend_client, "provider_job", lambda _: {
        "state": "submitted", "provider_task_id": "paid-1", "poll_after_seconds": 5})
    service.GenerateService.execute_task(1)
    execution.publish.assert_called_once_with(task_pk=1, countdown=5)
    assert execution.writes[-1][0]["next_poll_at"] > 0


def test_poll_broker_failure_keeps_accepted_id_for_recovery(monkeypatch, execution):
    monkeypatch.setattr(service.aiend_client, "provider_job", lambda _: {
        "state": "submitted", "provider_task_id": "paid-1", "poll_after_seconds": 5})
    execution.publish.side_effect = service.CeleryClientError("offline broker")
    service.GenerateService.execute_task(1)
    assert execution.task.provider_task_id == "paid-1"
    assert execution.writes[-1][1]["defer"] is True
    execution.failed.assert_not_called()
    execution.settle.assert_not_called()


@pytest.mark.parametrize("reported_id,status,wire_id,terminal", [
    ("paid-1", "succeeded", "paid-1", True),
    ("paid-1", "succeeded", "different", False),
    ("", "succeeded", "", False),
    ("paid-1", "processing", "", False),
])
def test_invalid_delivery_stops_only_with_bound_terminal_evidence(
    monkeypatch, execution, reported_id, status, wire_id, terminal
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import requests
    from applications.hidata_aiend.src.controller.provider_job_controller import provider_job_router, video_factory
    from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
    from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_result_exception

    task = execution.task
    task.task_type = "text_to_video"
    task.provider_task_id = "paid-1"
    task.result_summary = {"_provider_job": {
        "phase": "polling", "provider_task_id": "paid-1",
        "route": {"model_code": "oasis-seedance-2-0", "provider_code": "oasis", "attempted_providers": ["oasis"]},
    }}
    handler = Mock()
    handler.poll_job.side_effect = terminal_provider_result_exception(
        provider_task_id=reported_id, provider_status=status, message="任务未交付有效结果",
        provider_request_id="private-trace",
    )
    monkeypatch.setattr(video_factory, "get_model", lambda _: (handler, None))
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "test-only")
    app = FastAPI()
    app.include_router(provider_job_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    responses = []
    with TestClient(app) as client:
        def post(**kwargs):
            res = client.post("/internal/provider-jobs", json=kwargs["json"], headers=kwargs["headers"])
            responses.append(res)
            body = res.json()
            if wire_id:
                body["data"]["terminal_output_task_id"] = wire_id
            return SimpleNamespace(ok=False, status_code=res.status_code, json=lambda: body)

        monkeypatch.setattr(requests, "post", post)
        service.GenerateService.execute_task(task.id)
    assert len(responses) == 1
    response = responses[0]
    assert response.status_code == 424 and "private-trace" not in response.text
    expected = {"error_code": "INVALID_PROVIDER_OUTPUT", "terminal_output_task_id": "paid-1"} if wire_id else None
    assert response.json()["data"] == expected
    handler.poll_job.assert_called_once()
    handler.submit_job.assert_not_called()
    assert task.provider_task_id == "paid-1"
    execution.settle.assert_not_called()
    if terminal:
        assert execution.failed.call_args.kwargs["error_code"] == "INVALID_PROVIDER_OUTPUT"
        execution.publish.assert_not_called()
    else:
        execution.failed.assert_not_called()
        execution.publish.assert_called_once()


@pytest.mark.parametrize("primary,backup", [
    ("xiaojuzi/xiaojuzi-seedance-2-5-full", "jinchuan/jinchuan-seedance-2-5"),
    ("jinchuan/jinchuan-seedance-2-5", "xiaojuzi/xiaojuzi-seedance-2-5-full"),
    ("rayix/rayix-seedance-2-0", "jinchuan/jinchuan-seedance-2-0"),
    ("jinchuan/jinchuan-seedance-2-0", "rayix/rayix-seedance-2-0"),
    ("huoshanfangzhou/doubao-seedance-2-0", "jinchuan/jinchuan-seedance-2-0"),
])
@pytest.mark.parametrize("failure", ["connect", "quota", "terminal", "uncertain", "http_500", "http_503", "html_502", "error_with_id"])
def test_seedance_http_adapter_failover_and_restart(monkeypatch, execution, primary, backup, failure, real_payload=False):
    import httpx
    import requests
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from applications.hidata_aiend.src.controller.provider_job_controller import provider_job_router
    from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    from applications.hidata_aiend.src.provider.rayix import rayix_video as rayix

    primary_provider, primary_model = primary.split("/")
    backup_provider, backup_model = backup.split("/")
    models = [SimpleNamespace(code=code, provider=SimpleNamespace(code=provider))
              for provider, code in [(primary_provider, primary_model), (backup_provider, backup_model)]]
    execution.task.model = models[0]
    execution.task.task_type = "image_to_video" if real_payload else "text_to_video"
    monkeypatch.setattr(policies, "select_fallback_model", execution.fallback)
    monkeypatch.setattr(policies, "read_access", lambda _: policies.ModelAccess())
    monkeypatch.setattr(policies, "read_provider_policy", lambda _: policies.ProviderPolicy(
        enabled_provider_codes=[primary_provider, backup_provider], primary_provider_code=primary_provider))
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: next((m for m in models if m.code == code), None))
    monkeypatch.setattr(service.GenerateService, "_build_aiend_payload", execution.build_payload if real_payload else lambda task: {
        "model": task.model.code, "prompt": "A blue ball", "duration": 5, "ratio": "16:9", "resolution": "720p"})
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "offline-secret")
    monkeypatch.setenv("DEV_AIEND_INTERNAL_SERVICE_SECRET", "offline-secret")
    for provider in ("JINCHUAN", "XIAOJUZI"):
        monkeypatch.setenv(provider + "_API_KEY", "test")
        monkeypatch.setenv(provider + "_ENDPOINT", "https://" + provider.lower() + ".invalid")
    monkeypatch.setattr(rayix.settings, "RAYIX_API_KEY", "test")
    monkeypatch.setattr(rayix.settings, "RAYIX_ENDPOINT", "https://rayix.invalid")
    calls = []
    def transport(method, url, **kwargs):
        provider = url.split("/")[2].split(".")[0]
        calls.append((provider, method))
        if provider == primary_provider:
            if failure == "connect":
                raise httpx.ConnectTimeout("offline")
            if failure == "uncertain":
                raise httpx.ReadTimeout("unknown paid POST")
            if failure == "quota":
                return httpx.Response(429, json={"error": {"code": "quota", "message": "busy"}})
            if failure.startswith('http_'):
                return httpx.Response(int(failure[5:]), json={"error": {"code": "upstream_error", "message": "FullCup submit failed"}})
            if failure == 'html_502':
                return httpx.Response(502, text='<html>Bad Gateway</html>')
            if failure == 'error_with_id' and method == 'POST':
                return httpx.Response(500, json={'id':'primary-paid', 'task_id':'primary-paid'})
            if method == "GET" and failure == "terminal":
                return httpx.Response(200, json={"id": "primary-paid", "task_id": "primary-paid", "status": "failed"})
        task_id = "primary-paid" if provider == primary_provider else "backup-paid"
        if method == "POST":
            return httpx.Response(200, json={"id": task_id, "task_id": task_id})
        return httpx.Response(200, json={"id": task_id, "task_id": task_id,
            "status": "completed" if provider == "xiaojuzi" else "succeeded",
            "metadata": {"url": "https://cdn.invalid/video.mp4"}, "result_url": "https://cdn.invalid/video.mp4",
            "content": {"video_url": "https://cdn.invalid/video.mp4"}})
    monkeypatch.setattr(httpx, "request", transport)
    from volcenginesdkarkruntime import Ark
    from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_video import hsfz_video
    ark_http = httpx.Client(transport=httpx.MockTransport(lambda request: transport(request.method, str(request.url))))
    monkeypatch.setattr(hsfz_video, "client", Ark(api_key="test", base_url="https://huoshanfangzhou.invalid",
                                               http_client=ark_http, max_retries=0))
    app = FastAPI()
    app.include_router(provider_job_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    with ark_http, TestClient(app) as http:
        def post(url, **kwargs):
            response = http.post("/internal/provider-jobs", json=kwargs["json"], headers=kwargs["headers"])
            result = requests.Response()
            result.status_code, result._content = response.status_code, response.content
            return result
        monkeypatch.setattr(requests, "post", post)
        service.GenerateService.execute_task(1)
        if failure == "terminal":
            service.GenerateService.execute_task(1)
        if failure == "uncertain":
            assert calls == [(primary_provider, "POST")]
            execution.failed.assert_called_once()
            execution.settle.assert_not_called()
            return
        if failure == 'error_with_id':
            assert calls == [(primary_provider, 'POST')]
            assert execution.task.provider_task_id == 'primary-paid'
            service.GenerateService.execute_task(1)
            assert calls == [(primary_provider, 'POST'), (primary_provider, 'GET')]
            execution.failed.assert_not_called()
            execution.success.assert_called_once()
            execution.settle.assert_called_once()
            return
        assert calls[-1] == (backup_provider, "POST")
        assert execution.task.provider_task_id == "backup-paid"
        assert execution.task.pricing_snapshot["quoted"] == 10
        assert execution.task.result_summary["_provider_job"]["route"]["attempted_providers"] == [primary_provider, backup_provider]
        service.GenerateService.execute_task(1)
    assert calls[-1] == (backup_provider, "GET")
    assert calls.count((backup_provider, "POST")) == 1
    execution.failed.assert_not_called()
    execution.success.assert_called_once()
    execution.settle.assert_called_once()
    assert execution.task.task_id == "same-task"
    assert execution.task.model is models[0]


@pytest.mark.parametrize("failure", ["connect", "quota", "terminal", "http_500", "http_503", "html_502", "uncertain", "error_with_id"])
@pytest.mark.parametrize("duration", [5, 5.0])
def test_canvas_omni_reference_falls_back_from_fullcup_to_rayix(monkeypatch, execution, failure, duration):
    """Canvas stores an input mode, while route capabilities name task modes."""
    execution.task.params = {"generation_mode": "omni_reference", "duration": duration,
                             "resolution": "720p", "ratio": "16:9", "generate_audio": True}
    execution.task.prompt = "A blue ball"
    execution.task.negative_prompt = None
    execution.task.input_files = [{"role": "reference_image", "public_url": "https://example.com/input.png"}]
    test_seedance_http_adapter_failover_and_restart(
        monkeypatch, execution,
        "jinchuan/jinchuan-seedance-2-0", "rayix/rayix-seedance-2-0", failure, real_payload=True,
    )


@pytest.mark.parametrize("status", [400, 402, 429, 422, 503])
def test_failed_primary_and_secondary_complete_same_task_on_third_provider(monkeypatch, execution, status):
    calls = []
    if status == 422:
        execution.task.provider_task_id = "failed-primary"
        execution.task.result_summary = {"_provider_job": {"phase": "polling", "provider_task_id": "failed-primary"}}

    def provider(request):
        calls.append(request)
        if len(calls) < 3:
            raise service.AiendClientError("provider rejected", status_code=status,
                                           submission_rejected=status == 503)
        return {"state": "completed", "provider_task_id": "third-result", "result": {"images": [{"url": "https://example.com/out.png"}]}}

    monkeypatch.setattr(service.aiend_client, "provider_job", provider)
    # APIYI uses the synchronous generation entry point.
    monkeypatch.setattr(service.aiend_client, "generate", lambda **kw: provider(
        {"action": "submit", "model": kw["payload"]["model"], "payload": kw["payload"], "provider_task_id": ""})["result"])
    service.GenerateService.execute_task(1)
    assert len(calls) == 3
    assert calls[1]["model"] == "azure_openai/azure-gpt-image-2-image-edit"
    assert calls[2]["model"] == "apiyi/gpt-image-2-image-edit"
    assert calls[1]["provider_task_id"] == calls[2]["provider_task_id"] == ""
    assert calls[2]["payload"]["images"] == ["https://example.com/input.png"]
    assert execution.task.model is execution.models[0]
    execution.failed.assert_not_called()
    execution.success.assert_called_once()
    execution.settle.assert_called_once()


def test_restart_polls_only_the_fallback_provider(monkeypatch, execution):
    calls = []

    def provider(request):
        calls.append(request)
        if len(calls) == 1:
            raise service.AiendClientError("balance", status_code=402)
        if len(calls) == 2:
            return {"state": "submitted", "provider_task_id": "alternate-1"}
        assert request["action"] == "poll"
        assert request["provider_task_id"] == "alternate-1"
        return {"state": "completed", "provider_task_id": "alternate-1", "result": {"images": []}}

    monkeypatch.setattr(service.aiend_client, "provider_job", provider)
    service.GenerateService.execute_task(1)
    service.GenerateService.execute_task(1)
    assert len(calls) == 3
    assert calls[1]["model"] == calls[2]["model"] == "azure_openai/azure-gpt-image-2-image-edit"
    execution.failed.assert_not_called()
    execution.success.assert_called_once()


def test_seedance25_fullcup_primary_submits_and_records_fullcup(monkeypatch, execution):
    fullcup = SimpleNamespace(code="jinchuan-seedance-2-5", provider=SimpleNamespace(code="jinchuan"))
    monkeypatch.setattr(policies, "read_access", lambda code: policies.ModelAccess())
    monkeypatch.setattr(policies, "read_provider_policy", lambda family:
                        policies.ProviderPolicy(enabled_provider_codes=["jinchuan", "xiaojuzi"], primary_provider_code="jinchuan"))
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: fullcup if code == fullcup.code else None)
    execution.task.model = policies.select_generation_model(7, "xiaojuzi-seedance-2-5-full")
    execution.task.task_type = "text_to_video"
    execution.task.started_at = None
    call = Mock(return_value={"state": "submitted", "provider_task_id": "fullcup-task"})
    monkeypatch.setattr(service.aiend_client, "provider_job", call)

    service.GenerateService._advance_routed_generation(execution.task)

    assert call.call_args.args[0]["model"] == "jinchuan/jinchuan-seedance-2-5"
    saved = execution.writes[-1][0]
    assert saved["route"]["provider_code"] == "jinchuan"
    assert saved["route"]["model_code"] == "jinchuan-seedance-2-5"
    assert saved["provider_task_id"] == "fullcup-task"


def test_exhaustion_fails_once_and_uncertain_submission_never_switches(monkeypatch, execution):
    call = Mock(side_effect=service.AiendClientError("balance", status_code=402))
    monkeypatch.setattr(service.aiend_client, "provider_job", call)
    monkeypatch.setattr(service.aiend_client, "generate", call)
    service.GenerateService.execute_task(1)
    assert call.call_count == 3
    execution.failed.assert_called_once()
    execution.settle.assert_not_called()
    execution.task.result_summary = {}
    execution.task.provider_task_id = None
    execution.failed.reset_mock()
    call.reset_mock(side_effect=True)
    call.side_effect = TimeoutError("unknown submission")
    service.GenerateService.execute_task(1)
    assert call.call_count == 1
    execution.failed.assert_called_once()
    assert execution.failed.call_args.kwargs["error_code"] == "PROVIDER_SUBMISSION_UNKNOWN"
    assert execution.task.result_summary["_provider_job"]["phase"] == "unknown"
    assert execution.task.result_summary["_provider_job"]["submission_error_code"] == "TimeoutError"


def test_rejected_checkpoint_resumes_on_next_provider_with_real_django_models(monkeypatch, execution):
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask

    provider = AiProvider(id=1, code="wavespeed")
    model = AiModel(id=1, code="gpt-image-2-image-edit", provider=provider)
    task = GenerateTask(id=1, user_id=7, task_id="same-task", task_type="image_to_image", model=model)
    task.prompt = "edit"
    task.params = {"size": "2k", "quality": "medium"}
    task.input_files = [{"role": "reference_image", "public_url": "https://example.com/input.png"}]
    monkeypatch.setattr(service.GenerateService, "_build_aiend_payload", execution.build_payload)
    task.result_summary = {"_provider_job": {
        "phase": "rejected", "status_code": 402,
        "route": {"provider_code": "wavespeed", "model_code": model.code,
                  "attempted_providers": ["wavespeed"]},
    }}
    call = Mock(return_value={"state": "completed", "provider_task_id": "new", "result": {"images": []}})
    monkeypatch.setattr(service.aiend_client, "provider_job", call)
    assert service.GenerateService._advance_routed_generation(task) == {"images": []}
    assert call.call_args.args[0]["model"] == "azure_openai/azure-gpt-image-2-image-edit"
    assert call.call_args.args[0]["payload"]["images"] == ["https://example.com/input.png"]
    assert model.code == "gpt-image-2-image-edit"
    assert model.provider.code == provider.code == "wavespeed"


def test_unknown_submission_ends_instead_of_waiting_forever(monkeypatch, execution):
    from datetime import timedelta
    from django.utils import timezone

    execution.task.created_at = timezone.now() - timedelta(hours=2)
    execution.task.result_summary = {"_provider_job": {"phase": "unknown"}}
    call = Mock()
    monkeypatch.setattr(service.aiend_client, "provider_job", call)
    service.GenerateService.execute_task(1)
    call.assert_not_called()
    execution.failed.assert_called_once()
    assert execution.failed.call_args.kwargs["error_code"] == "PROVIDER_SUBMISSION_UNKNOWN"
    assert "无法确认" in execution.failed.call_args.kwargs["error_message"]
    execution.settle.assert_not_called()


@pytest.mark.parametrize("checkpoint", [
    {"phase": "polling", "provider_task_id": "accepted-1"},
    {"phase": "completed", "provider_task_id": "accepted-1", "result": {"images": []}},
])
def test_known_job_or_result_is_preserved_when_checkpoint_write_fails(monkeypatch, execution, checkpoint):
    monkeypatch.setattr(service.GenerateService, "_advance_routed_generation",
                        Mock(side_effect=service.ProviderSubmissionUnknown(checkpoint)))
    service.GenerateService.execute_task(1)
    execution.failed.assert_not_called()
    saved = execution.task.result_summary["_provider_job"]
    assert saved == {**checkpoint, "next_poll_at": saved["next_poll_at"]}
    assert execution.writes[-1][1]["defer"]
    execution.publish.assert_called_once_with(task_pk=1, countdown=5)


@pytest.mark.parametrize("elapsed_seconds, expired", [(119, False), (120, True), (7200, True)])
def test_legacy_poll_deadline_starts_reconciliation_without_refunding(monkeypatch, execution, elapsed_seconds, expired):
    from datetime import timedelta
    from django.utils import timezone

    now = timezone.now()
    monkeypatch.setattr(service.timezone, "now", lambda: now)
    monkeypatch.setattr(service.settings, "GENERATION_TASK_TIMEOUT_SECONDS", 120)
    execution.task.submitted_at = now - timedelta(seconds=elapsed_seconds)
    execution.task.provider_task_id = "accepted-1"
    execution.task.result_summary = {"_provider_job": {
        "phase": "polling", "provider_task_id": "accepted-1",
    }}
    call = Mock(return_value={"state": "processing", "provider_task_id": "accepted-1"})
    monkeypatch.setattr(service.aiend_client, "provider_job", call)
    service.GenerateService.execute_task(1)
    execution.failed.assert_not_called()
    call.assert_called_once()
    assert call.call_args.args[0]["action"] == "poll"
    assert call.call_args.args[0]["provider_task_id"] == "accepted-1"
    assert bool(execution.writes[-1][0].get("reconciliation_required")) is expired
    execution.publish.assert_called_once_with(task_pk=1, countdown=60 if expired else 5)


@pytest.mark.parametrize("quoted,accepted,expired", [
    ("xiaojuzi-seedance-2-5-full", "jinchuan-seedance-2-5", False),
    ("jinchuan-seedance-2-5", "xiaojuzi-seedance-2-5-full", True),
])
def test_poll_deadline_follows_accepted_route_without_repricing(monkeypatch, execution, quoted, accepted, expired):
    from datetime import timedelta
    from django.utils import timezone

    monkeypatch.setattr(service.settings, "GENERATION_TASK_TIMEOUT_SECONDS", 2700)
    task = execution.task
    task.task_type = "text_to_video"
    task.model = SimpleNamespace(code=quoted, provider=SimpleNamespace(code=quoted.split("-")[0]))
    task.submitted_at = timezone.now() - timedelta(hours=1)
    task.provider_task_id = "accepted-1"
    task.result_summary = {"_provider_job": {
        "phase": "polling", "provider_task_id": task.provider_task_id,
        "route": {"model_code": accepted, "provider_code": accepted.split("-")[0]},
    }}
    call = Mock(return_value={"state": "processing", "provider_task_id": task.provider_task_id})
    monkeypatch.setattr(service.aiend_client, "provider_job", call)
    service.GenerateService.execute_task(task.id)
    execution.failed.assert_not_called()
    call.assert_called_once()
    assert call.call_args.args[0]["action"] == "poll"
    assert call.call_args.args[0]["provider_task_id"] == "accepted-1"
    assert bool(execution.writes[-1][0].get("reconciliation_required")) is expired
    execution.publish.assert_called_once_with(task_pk=1, countdown=60 if expired else 5)
    assert task.model.code == quoted and task.pricing_snapshot == {"quoted": 10}
    execution.settle.assert_not_called()


def test_completed_result_survives_elapsed_deadline(monkeypatch, execution):
    from datetime import timedelta
    from django.utils import timezone

    execution.task.submitted_at = timezone.now() - timedelta(hours=2)
    execution.task.result_summary = {"_provider_job": {
        "phase": "completed", "provider_task_id": "accepted-1", "result": {"images": []},
    }}
    call = Mock()
    monkeypatch.setattr(service.aiend_client, "provider_job", call)
    service.GenerateService.execute_task(1)
    execution.failed.assert_not_called()
    execution.success.assert_called_once()
    call.assert_not_called()


@pytest.mark.asyncio
async def test_explicit_provider_error_certainty_survives_http_boundary(monkeypatch):
    import json
    from starlette.requests import Request
    from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
    from applications.hidata_backend.hidata_common_backend.src.config import aiend_client as client_module

    response = await business_exception_handler(
        Request({"type": "http", "method": "POST", "path": "/internal/provider-jobs", "headers": []}),
        BusinessException("provider unavailable", 503, submission_rejected=True),
    )
    payload = json.loads(response.body)
    monkeypatch.setattr(client_module.requests, "post", lambda **kw:
                        SimpleNamespace(ok=False, status_code=503, json=lambda: payload))
    with pytest.raises(service.AiendClientError) as error:
        service.aiend_client._post("/internal/provider-jobs", {})
    assert error.value.submission_rejected is True
