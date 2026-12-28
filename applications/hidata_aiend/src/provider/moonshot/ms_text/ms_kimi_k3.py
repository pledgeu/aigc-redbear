from __future__ import annotations

from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.text_schema import TextGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class MsKimiK3:
    """Kimi K3 Chat Completions 参数适配器。"""

    model_code = "kimi-k3"
    MAX_COMPLETION_TOKENS = 1_048_576
    REASONING_EFFORTS: ClassVar[set[str]] = {"low", "high", "max"}
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {
        "prediction",
        "prompt_cache_key",
        "safety_identifier",
        "tool_choice",
        "tools",
    }

    @staticmethod
    def _build_messages(request: TextGenerateRequest) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": ([{"type": "text", "text": request.prompt}] + [{"type": "image_url", "image_url": {"url": url}} for url in request.images]) if request.images else request.prompt})
        return messages

    @classmethod
    def _get_provider_options(cls, request: TextGenerateRequest) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            fields = ", ".join(sorted(unsupported))
            raise BusinessException(f"Kimi K3不支持以下Provider参数：{fields}", 400)

        tools = options.get("tools")
        if tools is not None:
            if (
                not isinstance(tools, list)
                or not tools
                or len(tools) > 128
                or any(not isinstance(tool, dict) or not tool for tool in tools)
            ):
                raise BusinessException("tools必须是1到128个非空对象组成的列表", 400)

        tool_choice = options.get("tool_choice")
        if tool_choice is not None:
            valid_string = isinstance(tool_choice, str) and tool_choice in {
                "auto",
                "none",
                "required",
            }
            valid_object = isinstance(tool_choice, dict) and bool(tool_choice)
            if not valid_string and not valid_object:
                raise BusinessException(
                    "tool_choice必须为auto、none、required或指定函数对象", 400
                )
            if tools is None and tool_choice != "none":
                raise BusinessException("设置tool_choice时必须同时提供tools", 400)

        for field_name in ("prompt_cache_key", "safety_identifier"):
            value = options.get(field_name)
            if value is not None and (
                not isinstance(value, str)
                or not value.strip()
                or len(value.strip()) > 200
            ):
                raise BusinessException(
                    f"{field_name}必须是长度不超过200的非空字符串", 400
                )
            if value is not None:
                options[field_name] = value.strip()

        prediction = options.get("prediction")
        if prediction is not None and (
            not isinstance(prediction, dict) or not prediction
        ):
            raise BusinessException("prediction必须是非空对象", 400)
        return options

    @staticmethod
    def _validate_response_format(response_format: dict[str, Any] | None) -> None:
        if response_format is None:
            return
        format_type = response_format.get("type")
        if format_type not in {"text", "json_object", "json_schema"}:
            raise BusinessException(
                "response_format.type只允许text、json_object或json_schema", 400
            )
        if format_type == "json_schema":
            json_schema = response_format.get("json_schema")
            if not isinstance(json_schema, dict):
                raise BusinessException(
                    "json_schema模式必须提供response_format.json_schema", 400
                )
            if (
                not isinstance(json_schema.get("name"), str)
                or not json_schema["name"].strip()
            ):
                raise BusinessException("json_schema.name必须是非空字符串", 400)
            if not isinstance(json_schema.get("schema"), dict):
                raise BusinessException("json_schema.schema必须是对象", 400)

    @classmethod
    def build_params(
        cls, request: TextGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        options = cls._get_provider_options(request)

        if not request.thinking:
            raise BusinessException("Kimi K3始终开启思考模式", 400)
        if (
            request.reasoning_effort is not None
            and request.reasoning_effort not in cls.REASONING_EFFORTS
        ):
            raise BusinessException(
                "Kimi K3的reasoning_effort只允许low、high或max", 400
            )

        max_completion_tokens = request.max_completion_tokens
        if max_completion_tokens is None and "max_tokens" in request.model_fields_set:
            max_completion_tokens = request.max_tokens
        if (
            max_completion_tokens is not None
            and max_completion_tokens > cls.MAX_COMPLETION_TOKENS
        ):
            raise BusinessException(
                "Kimi K3的max_completion_tokens不能超过1048576", 400
            )

        if request.stop is not None:
            if len(request.stop) > 5:
                raise BusinessException("Kimi K3最多支持5个停止词", 400)
            if any(len(value.encode("utf-8")) > 32 for value in request.stop):
                raise BusinessException("Kimi K3的每个停止词不能超过32字节", 400)
        if request.logprobs or request.top_logprobs is not None:
            raise BusinessException("Kimi K3不支持logprobs或top_logprobs", 400)
        cls._validate_response_format(request.response_format)

        params: dict[str, Any] = {
            "model": context.model_id,
            "messages": cls._build_messages(request),
            "stream": False,
        }
        if max_completion_tokens is not None:
            params["max_completion_tokens"] = max_completion_tokens
        if request.reasoning_effort is not None:
            params["reasoning_effort"] = request.reasoning_effort
        if request.stop is not None:
            params["stop"] = request.stop
        if request.response_format is not None:
            params["response_format"] = request.response_format

        for field_name in cls.PROVIDER_OPTION_KEYS:
            value = options.get(field_name)
            if value is not None:
                params[field_name] = value

        # K3固定temperature=1、top_p=0.95、n=1、惩罚系数=0，禁止透传通用默认值。
        return params
