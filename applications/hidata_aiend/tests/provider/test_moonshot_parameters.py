from typing import Any

import pytest

from applications.hidata_aiend.src.provider.moonshot.ms_client import MsClient
from applications.hidata_aiend.src.provider.moonshot.ms_text.ms_kimi_k3 import MsKimiK3
from applications.hidata_aiend.src.provider.moonshot.ms_text.ms_text import MsText
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.text_schema import TextGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


def make_context() -> ProviderContext:
    return ProviderContext(
        provider_code="moonshot",
        model_code="kimi-k3",
        model_id="kimi-k3",
    )


def test_kimi_k3_maps_documented_parameters() -> None:
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "查询天气",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    request = TextGenerateRequest(
        model="kimi-k3",
        prompt="查询北京天气",
        system_prompt="你是天气助手",
        max_completion_tokens=8192,
        reasoning_effort="max",
        stop=["一", "二", "三", "四", "五"],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "weather",
                "strict": True,
                "schema": {"type": "object", "properties": {}},
            },
        },
        provider_options={
            "tools": tools,
            "tool_choice": "required",
            "prompt_cache_key": "weather-session",
            "safety_identifier": "user-hash",
            "prediction": {"type": "content", "content": "北京天气"},
        },
    )

    params = MsKimiK3.build_params(request, make_context())

    assert params["model"] == "kimi-k3"
    assert params["messages"] == [
        {"role": "system", "content": "你是天气助手"},
        {"role": "user", "content": "查询北京天气"},
    ]
    assert params["max_completion_tokens"] == 8192
    assert params["reasoning_effort"] == "max"
    assert params["stop"] == ["一", "二", "三", "四", "五"]
    assert params["tools"] == tools
    assert params["tool_choice"] == "required"
    assert params["prompt_cache_key"] == "weather-session"
    assert params["safety_identifier"] == "user-hash"
    assert params["prediction"] == {"type": "content", "content": "北京天气"}
    assert "temperature" not in params
    assert "top_p" not in params


def test_kimi_k3_uses_provider_default_output_limit_when_not_explicit() -> None:
    request = TextGenerateRequest(model="kimi-k3", prompt="你好")

    params = MsKimiK3.build_params(request, make_context())

    assert "max_completion_tokens" not in params


@pytest.mark.parametrize(
    ("request_options", "message"),
    [
        ({"thinking": False}, "始终开启"),
        ({"stop": ["a" * 33]}, "32字节"),
        ({"response_format": {"type": "yaml"}}, "response_format"),
        ({"logprobs": True, "top_logprobs": 3}, "logprobs"),
        ({"provider_options": {"tools": []}}, "tools"),
        ({"provider_options": {"tool_choice": "required"}}, "tools"),
        ({"provider_options": {"unknown": True}}, "unknown"),
    ],
)
def test_kimi_k3_rejects_invalid_parameters(
    request_options: dict[str, Any], message: str
) -> None:
    request = TextGenerateRequest(
        model="kimi-k3",
        prompt="你好",
        **request_options,
    )

    with pytest.raises(BusinessException, match=message):
        MsKimiK3.build_params(request, make_context())


def test_moonshot_client_avoids_duplicate_v1_path() -> None:
    client = MsClient()
    client.endpoint = "https://api.moonshot.cn/v1"

    assert client._build_url("/v1/chat/completions") == (
        "https://api.moonshot.cn/v1/chat/completions"
    )


def test_moonshot_client_maps_insufficient_quota() -> None:
    with pytest.raises(BusinessException, match="额度不足") as exc_info:
        MsClient._raise_response_error(
            429,
            {
                "error": {
                    "message": "account suspended",
                    "type": "exceeded_current_quota_error",
                }
            },
        )

    assert exc_info.value.status_code == 402


def test_kimi_response_preserves_tool_calls_in_metadata() -> None:
    response = {
        "id": "cmpl-123",
        "object": "chat.completion",
        "created": 123456,
        "model": "kimi-k3",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "internal reasoning",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {
                                "name": "get_weather",
                                "arguments": '{"city":"北京"}',
                            },
                        }
                    ],
                },
            }
        ],
        "usage": {"total_tokens": 100, "cached_tokens": 20},
    }

    result = MsText._build_response(response, make_context())

    assert result.provider_request_id == "cmpl-123"
    assert result.finish_reason == "tool_calls"
    assert result.provider_metadata["has_reasoning_content"] is True
    assert result.provider_metadata["tool_calls"][0]["id"] == "call-1"
    assert '"tool_calls"' in result.content
