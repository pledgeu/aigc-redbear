from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import setup_django
setup_django()

from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import CanvasRunRequestSchema
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import CanvasGenerationService as Service
from applications.hidata_backend.hidata_canvas_backend.src.client.common_backend_client import CommonBackendClient
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import BusinessException


def test_preview_uses_dispatch_builder_without_saving_or_exposing_costs(monkeypatch):
    request = CanvasRunRequestSchema.model_validate({
        "id": "21", "node_id": "image", "nodes": [{
            "id": "image", "type": "image", "x": 0, "y": 0,
            "inputs": {"prompt": "audit", "model": "gpt-image-2-5-text-to-image"},
            "config": {"resolution": "1k"},
        }],
    })
    current = SimpleNamespace(id=21, user_id=3, canvas_no="owned", revision=7)
    monkeypatch.setattr(Service, "_get_canvas", lambda **kw: current if kw == {"user_id": 3, "canvas_id": 21} else None)
    sent = []
    def quote(method, path, **kwargs):
        sent.append((path, kwargs["json"]))
        return {"quoted_point": 34, "expires_at": "2099-01-01T00:00:00Z", "quote_token": "private", "provider_cost": 12}
    monkeypatch.setattr(CommonBackendClient, "_request", quote)
    result = Service.quote_node(user_id=3, request=request, access_token="cookie", csrf_cookie_token="csrf", csrf_header_token="csrf")
    assert result == {"quoted_point": 34, "expires_at": "2099-01-01T00:00:00Z"}
    assert sent[0][0] == "/api/generation/quote"
    assert sent[0][1]["model_code"] == "gpt-image-2-5-text-to-image"
    assert sent[0][1]["params"]["resolution"] == "1k"
    assert sent[0][1]["params"]["canvas_context"]["canvas_id"] == 21


def test_preview_checks_canvas_ownership_before_building_quote(monkeypatch):
    request = CanvasRunRequestSchema(id="21", node_id="image")
    def missing(**kwargs):
        raise BusinessException("画布不存在", status_code=404)
    monkeypatch.setattr(Service, "_get_canvas", missing)
    with pytest.raises(BusinessException, match="画布不存在"):
        Service.quote_node(user_id=4, request=request, access_token="", csrf_cookie_token="", csrf_header_token="")


def test_expected_price_header_is_forwarded_only_for_new_clients(monkeypatch):
    calls = []
    def request(method, path, **kwargs):
        calls.append((path, kwargs.get("headers", {})))
        return {"quoted_point": 35, "quote_token": "receipt"} if path.endswith("/quote") else {"task_id": "old-client"}
    monkeypatch.setattr(CommonBackendClient, "_request", request)
    kwargs = dict(access_token="", csrf_cookie_token="", csrf_header_token="", idempotency_key="audit-request", payload={})
    CommonBackendClient.create_generation_task(**kwargs, expected_quote=34)
    assert calls[-1][1]["X-Generation-Expected-Point"] == "34"
    assert CommonBackendClient.create_generation_task(**kwargs)["task_id"] == "old-client"
    assert "X-Generation-Expected-Point" not in calls[-1][1]


def test_story_planner_keeps_the_billed_path_even_when_direct_text_is_available(monkeypatch):
    from unittest.mock import Mock
    from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_ai_execution_service import (
        canvas_ai_execution_service,
    )

    node = {
        "id": "planner", "type": "text",
        "data": {"storyKey": "plan", "storyTask": True, "storyOwner": "root", "storyRun": "r1"},
    }
    canvas = SimpleNamespace(id=21, user_id=3, canvas_no="owned", revision=7, nodes=[node], metadata={})
    monkeypatch.setattr(Service, "_get_canvas", lambda **kw: canvas)
    monkeypatch.setattr(Service, "_build_request", lambda *a: {"task_type": "text_to_text"})
    monkeypatch.setattr(canvas_ai_execution_service, "supports", lambda payload: True)
    create = Mock(return_value={"task_id": "GT-1", "status": "pending"})
    monkeypatch.setattr(CommonBackendClient, "create_generation_task", create)

    def update(*, mutate, **kwargs):
        assert mutate(canvas, node)
        return canvas, 8

    monkeypatch.setattr(Service, "_update_node", update)
    result = Service.run_node(
        user_id=3, canvas_id=21, node_id="planner", expected_revision=7,
        access_token="cookie", csrf_cookie_token="csrf", csrf_header_token="csrf",
        idempotency_key="original-key", expected_quote=34,
    )
    create.assert_called_once()
    assert create.call_args.kwargs["expected_quote"] == 34
    assert create.call_args.kwargs["idempotency_key"] == "original-key"
    assert node["runtime"]["task_id"] == result.task_id == "GT-1"
