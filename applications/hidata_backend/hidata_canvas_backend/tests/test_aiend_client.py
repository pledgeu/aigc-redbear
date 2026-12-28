from unittest.mock import Mock

import httpx
import pytest

from applications.hidata_backend.hidata_canvas_backend.src.client.aiend_client import (
    AiendClient,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    reset_request_id,
    set_request_id,
)


def test_real_generation_uses_aiend_capability_endpoint(monkeypatch) -> None:
    response = Mock(spec=httpx.Response)
    response.is_success = True
    response.json.return_value = {
        "code": 200,
        "success": True,
        "data": {"content": "ok", "model": "mock-text-v1"},
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(httpx, "post", post)

    result = AiendClient().generate("text", {"model": "mock", "prompt": "hello"})

    assert result["content"] == "ok"
    assert post.call_args.args[0].endswith("/hidata_aiend_text/generate")


def test_real_generation_propagates_request_id(monkeypatch) -> None:
    response = Mock(spec=httpx.Response)
    response.is_success = True
    response.json.return_value = {
        "code": 200,
        "success": True,
        "data": {"content": "ok"},
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(httpx, "post", post)
    token = set_request_id("canvas-cross-service")
    try:
        AiendClient().generate("text", {"prompt": "hello"})
    finally:
        reset_request_id(token)

    assert post.call_args.kwargs["headers"]["X-Request-ID"] == "canvas-cross-service"


def test_unknown_aiend_capability_is_rejected() -> None:
    with pytest.raises(BusinessException) as error:
        AiendClient().generate("unknown", {})

    assert error.value.status_code == 422
