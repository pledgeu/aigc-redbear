from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_aiend.src.controller.provider_job_controller import provider_job_router, video_factory
from applications.hidata_aiend.src.provider.moma.mm_video.mm_video import MmVideo, mm_client
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_video import OasVideo, oas_client
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClient, AiendClientError
from applications.hidata_backend.hidata_common_backend.src.service.provider_failover_policy import is_terminal_provider_failure


@pytest.mark.parametrize("status", ["failed", "succeeded"])
@pytest.mark.parametrize("adapter,client", [(OasVideo(), oas_client), (MmVideo(), mm_client)])
def test_poll_ignores_other_jobs_before_processing_status(monkeypatch, status, adapter, client):
    task = {"task_id": "other", "status": status, "content": {"video_url": "https://example.com/other.mp4"}}
    call = Mock(return_value={"data": task} if client is oas_client else task)
    monkeypatch.setattr(client, "request", call)
    with pytest.raises(BusinessException, match="任务ID不匹配") as error:
        adapter.poll_job("accepted", {}, None)
    assert error.value.status_code == 502
    assert not error.value.provider_error.get("terminal")
    call.assert_called_once()
    assert call.call_args.args[0] == "GET"


@pytest.mark.parametrize("adapter,client,task_id,code,expected", [
    (OasVideo(), oas_client, "accepted", "InputImageSensitiveContentDetected", "INPUT_CONTENT_POLICY_VIOLATION"),
    (MmVideo(), mm_client, "accepted", "InvalidParameter.TaskTypeConstraint", "INVALID_PARAMETER"),
    (OasVideo(), oas_client, "", "CONTENT_REJECTED", None),
    (MmVideo(), mm_client, "accepted", "UPSTREAM_BUSY", None),
])
def test_only_known_task_bound_rejections_stop_failover(monkeypatch, adapter, client, task_id, code, expected):
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "local-test")
    monkeypatch.setattr(video_factory, "get_model", lambda _: (adapter, None))
    monkeypatch.setattr(client, "request", Mock(return_value={
        "id": task_id, "status": "failed", "error": {"code": code}, "request_id": "private-trace",
    }))
    app = FastAPI()
    app.include_router(provider_job_router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    with TestClient(app) as http:
        response = http.post("/internal/provider-jobs", headers={"X-Service-Secret": "local-test"}, json={
            "family": "video", "model": "video-model", "action": "poll", "provider_task_id": "accepted",
        })
    assert response.status_code == 422
    assert response.json()["data"] == ({"error_code": expected} if expected else None)
    assert "private-trace" not in response.text
    decoded = AiendClient._error_code(response.json(), "AIEND_HTTP_422")
    error = AiendClientError(response.json()["message"], decoded, response.status_code)
    assert is_terminal_provider_failure(error) is bool(expected)
