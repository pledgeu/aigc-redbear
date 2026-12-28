from __future__ import annotations

import json
from typing import Any, ClassVar

from applications.hidata_aiend.src.provider.moonshot.ms_client import ms_client
from applications.hidata_aiend.src.provider.moonshot.ms_text.ms_kimi_k3 import MsKimiK3
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.text_schema import (
    TextGenerateRequest,
    TextGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


from applications.hidata_aiend.src.provider.moonshot.ms_text.ms_kimi_k31_pro import MsKimiK31Pro


class MsText:
    """月之暗面 Kimi 文本调用与统一响应转换。"""

    CHAT_PATH = "/v1/chat/completions"
    MODEL_HANDLERS: ClassVar[dict[str, type[MsKimiK3]]] = {
        MsKimiK3.model_code: MsKimiK3,
        MsKimiK31Pro.model_code: MsKimiK31Pro,
    }

    @classmethod
    def _get_model_handler(cls, context: ProviderContext) -> type[MsKimiK3]:
        model_code = context.model_code.strip().lower()
        handler = cls.MODEL_HANDLERS.get(model_code)
        if handler is None:
            raise BusinessException(f"Moonshot文本模型尚未注册：{model_code}", 500)
        return handler

    @classmethod
    def _build_request_params(
        cls, request: TextGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        return cls._get_model_handler(context).build_params(request, context)

    @staticmethod
    def _build_response(
        response: dict[str, Any], context: ProviderContext
    ) -> TextGenerateResponse:
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            raise BusinessException("Kimi未返回候选结果", 502)
        choice = choices[0]
        if not isinstance(choice, dict):
            raise BusinessException("Kimi返回了无效候选结果", 502)
        message = choice.get("message")
        if not isinstance(message, dict):
            raise BusinessException("Kimi未返回消息内容", 502)

        content = message.get("content")
        tool_calls = message.get("tool_calls")
        if not isinstance(content, str) or not content.strip():
            if isinstance(tool_calls, list) and tool_calls:
                content = json.dumps(
                    {"tool_calls": tool_calls},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            else:
                raise BusinessException("Kimi未返回有效文本内容", 502)

        provider_metadata: dict[str, Any] = {
            "object": response.get("object"),
            "model_code": context.model_code,
            "has_reasoning_content": bool(message.get("reasoning_content")),
        }
        if isinstance(tool_calls, list) and tool_calls:
            provider_metadata["tool_calls"] = tool_calls
        logprobs = choice.get("logprobs") or message.get("logprobs")
        if isinstance(logprobs, dict):
            provider_metadata["logprobs"] = logprobs

        request_id = response.get("id")
        request_id = str(request_id).strip() if request_id is not None else None
        model = str(response.get("model") or context.model_id).strip()
        created = response.get("created")
        created = (
            created
            if isinstance(created, int)
            and not isinstance(created, bool)
            and created >= 0
            else 0
        )
        return TextGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=request_id or None,
            model=model,
            created=created,
            content=content.strip(),
            finish_reason=(
                str(choice["finish_reason"]).strip()
                if choice.get("finish_reason") is not None
                else None
            ),
            usage=(
                response["usage"] if isinstance(response.get("usage"), dict) else None
            ),
            provider_metadata=provider_metadata,
        )

    def generate(
        self, request: TextGenerateRequest, context: ProviderContext
    ) -> TextGenerateResponse:
        response = ms_client.request(
            "POST",
            self.CHAT_PATH,
            json=self._build_request_params(request, context),
        )
        return self._build_response(response, context)


ms_text = MsText()
