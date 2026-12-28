from typing import Any

import pytest

from applications.hidata_backend.hidata_canvas_backend.src.client.aiend_client import (
    aiend_client,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_ai_execution_service import (
    CanvasAiExecutionService,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


def _text_payload(prompt: str = "Describe a future city") -> dict[str, Any]:
    return {
        "model_code": "doubao-seed-2-1-pro",
        "task_type": "text_to_text",
        "prompt": prompt,
        "params": {
            "temperature": 0.4,
            "canvas_context": {"canvas_id": 7, "node_id": "text-1"},
        },
        "input_files": [],
    }


@pytest.fixture(autouse=True)
def clear_direct_tasks() -> None:
    CanvasAiExecutionService._tasks.clear()
    CanvasAiExecutionService._idempotency.clear()


def test_text_node_mock_executes_through_aiend_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CANVAS_AIEND_DIRECT_TEXT_ENABLED", True)
    monkeypatch.setattr(settings, "INTEGRATION_MOCK_ENABLED", True)
    calls: list[tuple[str, str]] = []

    def mock_generate(request_id: str, prompt: str) -> dict[str, Any]:
        calls.append((request_id, prompt))
        return {
            "request_id": request_id,
            "output_text": f"mock:{prompt}",
            "provider": "mock",
            "model": "mock-text-v1",
        }

    monkeypatch.setattr(aiend_client, "mock_generate", mock_generate)
    payload = _text_payload()

    first = CanvasAiExecutionService.submit(
        payload=payload,
        idempotency_key="canvas-direct-text-1",
    )
    second = CanvasAiExecutionService.submit(
        payload=payload,
        idempotency_key="canvas-direct-text-1",
    )

    assert first["task_id"].startswith("canvas-ai-")
    assert first == second
    assert len(calls) == 1
    assert first["outputs"][0]["content"] == "mock:Describe a future city"
    assert first["outputs"][0]["metadata"]["execution_owner"] == "hidata_aiend"
    assert first["outputs"][0]["metadata"]["execution_mode"] == "mock"


def test_production_text_node_uses_normalized_aiend_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CANVAS_AIEND_DIRECT_TEXT_ENABLED", True)
    monkeypatch.setattr(settings, "INTEGRATION_MOCK_ENABLED", False)
    captured: dict[str, Any] = {}

    def generate(modality: str, payload: dict[str, Any]) -> dict[str, Any]:
        captured.update({"modality": modality, "payload": payload})
        return {
            "provider_name": "ark",
            "provider_request_id": "provider-request-1",
            "model": payload["model"],
            "content": "normalized AIEND result",
            "usage": {"total_tokens": 12},
        }

    monkeypatch.setattr(aiend_client, "generate", generate)
    task = CanvasAiExecutionService.submit(
        payload=_text_payload(),
        idempotency_key="canvas-direct-text-2",
    )

    assert captured["modality"] == "text"
    assert captured["payload"] == {
        "model": "doubao-seed-2-1-pro",
        "prompt": "Describe a future city",
        "stream": False,
        "temperature": 0.4,
    }
    assert task["outputs"][0]["content"] == "normalized AIEND result"
    assert task["outputs"][0]["metadata"]["execution_mode"] == "production"


def test_idempotency_key_rejects_a_different_text_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CANVAS_AIEND_DIRECT_TEXT_ENABLED", True)
    monkeypatch.setattr(settings, "INTEGRATION_MOCK_ENABLED", True)
    monkeypatch.setattr(
        aiend_client,
        "mock_generate",
        lambda request_id, prompt: {
            "request_id": request_id,
            "output_text": prompt,
            "provider": "mock",
            "model": "mock-text-v1",
        },
    )
    CanvasAiExecutionService.submit(
        payload=_text_payload("first"),
        idempotency_key="canvas-direct-text-3",
    )

    with pytest.raises(BusinessException) as exc_info:
        CanvasAiExecutionService.submit(
            payload=_text_payload("different"),
            idempotency_key="canvas-direct-text-3",
        )

    assert exc_info.value.status_code == 409
