from applications.hidata_aiend.src.service.text_messages import build_text_messages
from typing import Any

from loguru import logger
from volcenginesdkarkruntime._exceptions import (
    ArkAPIConnectionError,
    ArkAPIError,
    ArkAPIStatusError,
    ArkAPITimeoutError,
    ArkRateLimitError,
)

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_client import (
    hsfz_client,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
)
from applications.hidata_aiend.src.schema.text_schema import (
    TextGenerateRequest,
    TextGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class HsfzText:
    """
    火山方舟文本生成Provider

    负责：
    - 将统一请求转换成官方请求
    - 调用火山方舟SDK
    - 将官方响应转换成统一响应
    """

    PROVIDER_OPTION_KEYS = {
        "service_tier",
    }

    def __init__(self):
        self.client = hsfz_client.get_ark_client()

    @staticmethod
    def _build_messages(request: TextGenerateRequest) -> list[dict[str, Any]]:
        return build_text_messages(request)

    @classmethod
    def _get_provider_options(cls, request: TextGenerateRequest) -> dict[str, Any]:
        """
        校验并取得火山方舟特有参数

        不允许把未知参数直接透传给官方SDK。
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(f"火山方舟不支持以下Provider参数：{field_names}"),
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
                message=("service_tier只允许auto或default"), status_code=400
            )

        return provider_options

    @classmethod
    def _build_request_params(
        cls, request: TextGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        """
        构造火山方舟官方请求参数
        """
        provider_options = cls._get_provider_options(request)

        if request.thinking and (request.logprobs or request.top_logprobs is not None):
            raise BusinessException(
                message=("豆包深度思考模式不支持logprobs或top_logprobs"),
                status_code=400,
            )

        params: dict[str, Any] = {
            "model": context.model_id,
            "messages": (cls._build_messages(request)),
            "stream": False,
            "thinking": {"type": ("enabled" if request.thinking else "disabled")},
        }

        # max_completion_tokens包含思考内容和最终回答。
        # 设置它时不再同时发送max_tokens，
        # 防止两个长度参数产生冲突。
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

    @staticmethod
    def _build_response(response, context: ProviderContext) -> TextGenerateResponse:
        """
        将火山方舟响应转换成统一响应
        """
        choices = getattr(response, "choices", None)

        if not choices:
            raise BusinessException(message="火山方舟未返回候选结果", status_code=502)

        choice = choices[0]

        message = getattr(choice, "message", None)

        if message is None:
            raise BusinessException(message="火山方舟未返回消息内容", status_code=502)

        content = getattr(message, "content", None)

        if not isinstance(content, str) or not content.strip():
            raise BusinessException(
                message="火山方舟未返回有效文本内容", status_code=502
            )

        usage = getattr(response, "usage", None)

        usage_data = usage.model_dump(exclude_none=True) if usage else None

        provider_metadata = {
            "object": getattr(response, "object", None),
            "service_tier": getattr(response, "service_tier", None),
            "moderation_hit_type": getattr(choice, "moderation_hit_type", None),
            "model_code": (context.model_code),
            # 不返回思考内容或加密内容，
            # 只记录上游是否提供过这些字段。
            "has_reasoning_content": bool(getattr(message, "reasoning_content", None)),
            "has_encrypted_content": bool(getattr(message, "encrypted_content", None)),
        }

        return TextGenerateResponse(
            provider_name=(context.provider_code),
            provider_request_id=getattr(response, "id", None),
            model=(getattr(response, "model", None) or context.model_id),
            created=(getattr(response, "created", 0) or 0),
            content=content,
            finish_reason=getattr(choice, "finish_reason", None),
            usage=usage_data,
            provider_metadata=(provider_metadata),
        )

    def generate(
        self, request: TextGenerateRequest, context: ProviderContext
    ) -> TextGenerateResponse:
        """
        调用火山方舟生成文本
        """
        params = self._build_request_params(request=request, context=context)

        try:
            response = self.client.chat.completions.create(**params)

        except ArkAPITimeoutError as exc:
            raise BusinessException(
                message="等待火山方舟响应超时", status_code=504
            ) from exc

        except ArkRateLimitError as exc:
            raise BusinessException(
                message="火山方舟服务繁忙，请稍后重试", status_code=503
            ) from exc

        except ArkAPIConnectionError as exc:
            raise BusinessException(
                message="无法连接火山方舟服务", status_code=502
            ) from exc

        except ArkAPIStatusError as exc:
            logger.bind(
                provider="huoshanfangzhou",
                model_code=context.model_code,
                provider_status_code=exc.status_code,
                provider_request_id=exc.request_id,
            ).error("火山方舟文本生成请求失败，error_body={}", str(exc.body)[:2000])
            raise BusinessException(
                message="火山方舟服务请求失败", status_code=502
            ) from exc

        except ArkAPIError as exc:
            raise BusinessException(
                message="火山方舟响应处理失败", status_code=502
            ) from exc

        return self._build_response(response=response, context=context)


hsfz_text = HsfzText()
