"""Focused integration seams for the source UI on the independent Canvas domain."""
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_canvas_backend.src.main import app  # noqa: F401
from applications.hidata_backend.hidata_canvas_backend.src.client.common_backend_client import CommonBackendClient
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import CanvasWriteSchema
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_contract_service import CanvasContractService
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import CanvasGenerationService
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_revision_service import restorable_document


def test_scene3d_uses_canonical_text_generation_with_source_contract():
    node = {"id": "model", "type": "scene3d", "inputs": {"prompt": "Build an animated duck", "model": "kimi-k3.1-pro"},
            "config": {"scene3d_mode": "make", "scene3d_duration": 8}, "data": {"scene3dVideoTaskId": "video-1"}}
    document = CanvasWriteSchema(nodes=[node])
    canvas = SimpleNamespace(id=21, canvas_no="CV21", revision=2, nodes=[node], edges=[])
    body = CanvasGenerationService._build_request(canvas, node)
    assert document.nodes[0].type == "scene3d"
    assert body["model_code"] == "kimi-k3.1-pro"
    assert body["task_type"] == "text_to_text"
    assert body["params"]["response_format"] == {"type": "json_object"}
    assert "hidata.scene3d.program.v1" in body["params"]["system_prompt"]
    assert body["params"]["canvas_context"]["canvas_id"] == 21


def test_source_owned_file_urls_resolve_to_canonical_file_identity():
    assert CanvasGenerationService._extract_file_ids(["/api/upload/content/12", {"file_id": 13}]) == [12, 13]
    assert CanvasGenerationService._extract_file_ids("https://example.com/image.png") == []


def test_canvas_submission_quotes_exact_body_and_forwards_quote_token(monkeypatch):
    calls = []
    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"quote_token": "signed-quote", "quoted_point": 3} if path.endswith("/quote") else {"task_id": "task-1"}
    monkeypatch.setattr(CommonBackendClient, "_request", request)
    payload = {"model_code": "kimi-k3.1-pro", "prompt": "duck", "params": {}}
    result = CommonBackendClient.create_generation_task(access_token="session", csrf_cookie_token="csrf", csrf_header_token="csrf", idempotency_key="stable-key", payload=payload)
    assert result["task_id"] == "task-1"
    assert [call[1] for call in calls] == ["/api/generation/quote", "/api/generation/tasks"]
    assert calls[0][2]["json"] == calls[1][2]["json"] == payload
    assert calls[1][2]["headers"]["X-Generation-Quote-Token"] == "signed-quote"


def test_runtime_projection_keeps_persisted_scene_video_identity():
    class Document:
        def model_dump(self, **kwargs):
            return {"nodes": [{"id": "3d", "type": "scene3d", "data": {"scene3dVideoTaskId": "film"},
                "runtime": {"task_id": "generation", "status": "success", "outputs": [{"content": "3D program"}]}}]}
    node = CanvasContractService.serialize(Document())["nodes"][0]
    assert node["outputText"] == "3D program"
    assert node["taskId"] == "generation"
    assert node["data"]["scene3dVideoTaskId"] == "film"


def test_history_restore_cannot_resume_paid_runtime_submission():
    restored = restorable_document({"nodes": [{"status": "running", "taskId": "paid", "runtime": {"status": "processing", "task_id": "paid", "generation_submission": {"idempotency_key": "original"}}}]})
    assert restored["nodes"][0]["runtime"]["task_id"] is None
    assert restored["nodes"][0]["runtime"]["generation_submission"] is None
