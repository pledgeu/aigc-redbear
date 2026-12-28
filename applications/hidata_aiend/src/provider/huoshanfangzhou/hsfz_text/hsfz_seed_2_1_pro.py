from applications.hidata_aiend.src.service.text_messages import build_text_messages
from typing import Any

from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
)
from applications.hidata_aiend.src.schema.text_schema import (
    TextGenerateRequest,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class HsfzSeed21Pro:
    """
    火山方舟 Doubao Seed 2.1 Pro文本模型。

    独立负责：
    - 消息构造
    - Provider参数校验
    - 模型请求参数构造
    """

    model_code = "doubao-seed-2-1-pro"

    PROVIDER_OPTION_KEYS = {
        "service_tier",
    }

    @staticmethod
    def _build_messages(request: TextGenerateRequest) -> list[dict[str, Any]]:
        return build_text_messages(request)

    @classmethod
    def _get_provider_options(
        cls,
        request: TextGenerateRequest,
    ) -> dict[str, Any]:
        """
        校验Provider特有参数。
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(
                    f"火山方舟Doubao Seed 2.1 Pro不支持以下Provider参数：{field_names}"
                ),
                status_code=400,
            )

        service_tier = provider_options.get("service_tier")

        if service_tier is not None and (
            not isinstance(service_tier, str)
            or service_tier
            not in {
                "auto",
                "default",
            }
        ):
            raise BusinessException(
                message=("service_tier只允许auto或default"),
                status_code=400,
            )

        return provider_options

    @classmethod
    def build_params(
        cls,
        request: TextGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        """
        构造官方文本生成请求参数。
        """
        provider_options = cls._get_provider_options(request)

        params: dict[str, Any] = {
            "model": context.model_id,
            "messages": cls._build_messages(request),
            "stream": False,
            "thinking": {"type": ("enabled" if request.thinking else "disabled")},
        }

        # max_completion_tokens包含
        # 思考内容和最终回答。
        if request.max_completion_tokens is not None:
            params["max_completion_tokens"] = request.max_completion_tokens

        elif request.max_tokens is not None:
            params["max_tokens"] = request.max_tokens

        if request.temperature is not None:
            params["temperature"] = request.temperature

        if request.top_p is not None:
            params["top_p"] = request.top_p

        if request.reasoning_effort is not None:
            params["reasoning_effort"] = request.reasoning_effort

        if request.stop is not None:
            params["stop"] = request.stop

        if request.frequency_penalty is not None:
            params["frequency_penalty"] = request.frequency_penalty

        if request.presence_penalty is not None:
            params["presence_penalty"] = request.presence_penalty

        if request.logprobs:
            params["logprobs"] = True

        if request.top_logprobs is not None:
            params["top_logprobs"] = request.top_logprobs

        if request.response_format is not None:
            params["response_format"] = request.response_format

        service_tier = provider_options.get("service_tier")

        if service_tier is not None:
            params["service_tier"] = service_tier

        return params
