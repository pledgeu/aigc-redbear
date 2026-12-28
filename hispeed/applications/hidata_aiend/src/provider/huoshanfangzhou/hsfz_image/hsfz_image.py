from typing import Any

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_5 import HsfzSeedream55

from loguru import logger
from volcenginesdkarkruntime._exceptions import (
    ArkAPIConnectionError,
    ArkAPIError,
    ArkAPIStatusError,
    ArkAPITimeoutError,
    ArkError,
    ArkRateLimitError,
)
from volcenginesdkarkruntime.types.images import (
    ContentGenerationTool,
    OptimizePromptOptions,
    SequentialImageGenerationOptions,
)

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_client import (
    hsfz_client,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_0_lite import (
    HsfzSeedream50Lite,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_0_pro import (
    HsfzSeedream50Pro,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class HsfzImage:
    """
    火山方舟图片生成Provider。

    负责：
    - 将统一图片请求转换成官方请求
    - 调用火山方舟Ark SDK
    - 将官方响应转换成统一响应
    """

    PROVIDER_OPTION_KEYS = {
        "optimize_prompt_options",
        "tools",
    }

    def __init__(self):
        self.client = hsfz_client.get_ark_client()

    @staticmethod
    def _dump_object(value: Any) -> dict[str, Any] | None:
        """
        将SDK响应对象转换成字典
        """
        if isinstance(value, dict):
            return dict(value)

        model_dump = getattr(value, "model_dump", None)

        if callable(model_dump):
            result = model_dump(exclude_none=True)

            if isinstance(result, dict):
                return result

        return None

    @classmethod
    def _get_provider_options(cls, request: ImageGenerateRequest) -> dict[str, Any]:
        """
        校验并取得火山方舟特有参数
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(f"火山方舟不支持以下Provider参数：{field_names}"),
                status_code=400,
            )

        optimize_prompt_options = provider_options.get("optimize_prompt_options")

        if optimize_prompt_options is not None:
            if not isinstance(optimize_prompt_options, dict):
                raise BusinessException(
                    message=("optimize_prompt_options必须是对象"), status_code=400
                )

            unsupported_option_keys = set(optimize_prompt_options) - {"mode"}

            if unsupported_option_keys:
                field_names = ", ".join(sorted(unsupported_option_keys))
                raise BusinessException(
                    message=(f"optimize_prompt_options不支持以下参数：{field_names}"),
                    status_code=400,
                )

            if optimize_prompt_options.get("mode") not in {"standard", "fast"}:
                raise BusinessException(
                    message=("optimize_prompt_options.mode只允许standard或fast"),
                    status_code=400,
                )

        tools = provider_options.get("tools")

        if tools is not None:
            if not isinstance(tools, list) or not tools:
                raise BusinessException(
                    message=("tools必须是非空对象列表"), status_code=400
                )

            if not all(
                isinstance(item, dict) and item.get("type") == "web_search"
                for item in tools
            ):
                raise BusinessException(
                    message=("Seedream 5.0 Lite的tools当前仅支持web_search"),
                    status_code=400,
                )

        return provider_options

    @staticmethod
    def _build_prompt(request: ImageGenerateRequest) -> str:
        """
        构造最终图片提示词。

        火山方舟没有独立negative_prompt和ratio字段，
        因此将其转换为自然语言约束。
        """
        prompt_parts = [request.prompt]

        if request.negative_prompt:
            prompt_parts.append(f"需要避免的内容：{request.negative_prompt}")

        # 如果size已经是明确像素尺寸，
        # 则由size直接决定宽高比，避免产生冲突。
        has_exact_pixel_size = request.size is not None and "x" in request.size.lower()

        if request.ratio and not has_exact_pixel_size:
            prompt_parts.append(f"画面宽高比要求：{request.ratio}")

        return "\n".join(prompt_parts)

    @classmethod
    def _build_request_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        """
        构造火山方舟官方图片请求参数
        """
        builders = {
            HsfzSeedream55.model_code: HsfzSeedream55,
            HsfzSeedream50Lite.model_code: HsfzSeedream50Lite,
            HsfzSeedream50Pro.model_code: HsfzSeedream50Pro,
        }
        builder = builders.get(context.model_code)
        if builder is None:
            raise BusinessException("当前火山图片模型未适配", 400)
        return builder.build_params(request=request, context=context)

    @classmethod
    def _build_response(
        cls, response: Any, context: ProviderContext
    ) -> ImageGenerateResponse:
        """
        将火山方舟响应转换成统一响应
        """
        response_error = getattr(response, "error", None)

        response_data = getattr(response, "data", None)

        if not isinstance(response_data, list) or not response_data:
            if response_error is not None:
                raise BusinessException(
                    message=("火山方舟图片生成失败"), status_code=502
                )

            raise BusinessException(message=("火山方舟未返回图片结果"), status_code=502)

        images: list[dict[str, Any]] = []

        for item in response_data:
            item_data = cls._dump_object(item)

            if item_data is None:
                raise BusinessException(
                    message=("火山方舟图片结果格式不正确"), status_code=502
                )

            image_data: dict[
                str,
                Any,
            ] = {}

            url = item_data.get("url")

            b64_json = item_data.get("b64_json")

            size = item_data.get("size")

            revised_prompt = item_data.get("revised_prompt")

            if isinstance(url, str) and url.strip():
                image_data["url"] = url.strip()

            if isinstance(b64_json, str) and b64_json.strip():
                image_data["b64_json"] = b64_json

            if isinstance(size, str) and size.strip():
                image_data["size"] = size.strip()

            if isinstance(revised_prompt, str) and revised_prompt.strip():
                image_data["revised_prompt"] = revised_prompt.strip()

            if "url" not in image_data and "b64_json" not in image_data:
                raise BusinessException(
                    message=("火山方舟图片结果缺少URL或Base64内容"), status_code=502
                )

            images.append(image_data)

        usage = getattr(response, "usage", None)

        usage_data = cls._dump_object(usage)

        response_tools = getattr(response, "tool", None)

        tools_data: list[dict[str, Any]] = []

        if isinstance(response_tools, list):
            for tool in response_tools:
                tool_data = cls._dump_object(tool)

                if tool_data is not None:
                    tools_data.append(tool_data)

        provider_metadata: dict[
            str,
            Any,
        ] = {
            "model_code": (context.model_code),
        }

        if tools_data:
            provider_metadata["tools"] = tools_data

        provider_request_id = (
            getattr(response, "id", None)
            or getattr(response, "request_id", None)
            or getattr(response, "_request_id", None)
        )

        if provider_request_id is not None:
            provider_request_id = str(provider_request_id)

        created = (
            getattr(response, "created_at", None)
            or getattr(response, "created", None)
            or 0
        )

        if not isinstance(created, int):
            created = 0

        response_model = getattr(response, "model", None)

        if not isinstance(response_model, str) or not response_model.strip():
            response_model = context.model_id

        return ImageGenerateResponse(
            provider_name=(context.provider_code),
            provider_request_id=(provider_request_id),
            provider_task_id=None,
            model=response_model,
            created=created,
            images=images,
            usage=usage_data,
            provider_metadata=(provider_metadata),
        )

    @staticmethod
    def _build_sdk_params(params: dict[str, Any]) -> dict[str, Any]:
        """把内部字典参数转换为 Ark SDK 要求的嵌套模型。"""
        sdk_params = dict(params)

        optimize_options = sdk_params.get("optimize_prompt_options")
        if isinstance(optimize_options, dict):
            sdk_params["optimize_prompt_options"] = OptimizePromptOptions(
                **optimize_options
            )

        sequence_options = sdk_params.get("sequential_image_generation_options")
        if isinstance(sequence_options, dict):
            sdk_params["sequential_image_generation_options"] = (
                SequentialImageGenerationOptions(**sequence_options)
            )

        tools = sdk_params.get("tools")
        if isinstance(tools, list):
            sdk_params["tools"] = [
                ContentGenerationTool(**tool) if isinstance(tool, dict) else tool
                for tool in tools
            ]

        return sdk_params

    def generate(
        self, request: ImageGenerateRequest, context: ProviderContext
    ) -> ImageGenerateResponse:
        """
        调用火山方舟生成图片
        """
        params = self._build_request_params(request=request, context=context)

        try:
            response = self.client.images.generate(**self._build_sdk_params(params))

        except ArkAPITimeoutError as exc:
            raise BusinessException(
                message="等待火山方舟图片生成超时", status_code=504
            ) from exc

        except ArkRateLimitError as exc:
            raise BusinessException(
                message=("火山方舟图片服务繁忙，请稍后重试"), status_code=503
            ) from exc

        except ArkAPIConnectionError as exc:
            raise BusinessException(
                message=("无法连接火山方舟图片服务"), status_code=502
            ) from exc

        except ArkAPIStatusError as exc:
            logger.bind(
                provider="huoshanfangzhou",
                model_code=context.model_code,
                provider_status_code=exc.status_code,
                provider_request_id=exc.request_id,
            ).error("火山方舟图片生成请求失败，error_body={}", str(exc.body)[:2000])
            if exc.status_code in {
                400,
                422,
            }:
                raise BusinessException(
                    message=("图片生成请求被供应商拒绝，请检查提示词或参考图片"),
                    status_code=400,
                ) from exc

            raise BusinessException(
                message=("火山方舟图片服务请求失败"), status_code=502
            ) from exc

        except ArkAPIError as exc:
            raise BusinessException(
                message=("火山方舟图片响应处理失败"), status_code=502
            ) from exc

        except ArkError as exc:
            raise BusinessException(
                message=("火山方舟图片生成失败"), status_code=502
            ) from exc

        return self._build_response(response=response, context=context)


hsfz_image = HsfzImage()
