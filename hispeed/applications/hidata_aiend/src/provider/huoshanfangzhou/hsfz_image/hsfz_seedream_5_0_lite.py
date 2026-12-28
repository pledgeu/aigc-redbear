from typing import Any

from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class HsfzSeedream50Lite:
    """
    火山方舟 Doubao Seedream 5.0 Lite图片模型。

    独立负责：
    - Provider参数校验
    - 提示词转换
    - 模型能力校验
    - 官方图片请求参数构造
    """

    model_code = "doubao-seedream-5-0-lite"

    PROVIDER_OPTION_KEYS = {
        "optimize_prompt_options",
        "tools",
    }

    @classmethod
    def _get_provider_options(
        cls,
        request: ImageGenerateRequest,
    ) -> dict[str, Any]:
        """
        校验并取得Provider特有参数。
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(
                    f"火山方舟Seedream 5.0 Lite不支持以下Provider参数：{field_names}"
                ),
                status_code=400,
            )

        optimize_prompt_options = provider_options.get("optimize_prompt_options")

        if optimize_prompt_options is not None:
            if not isinstance(optimize_prompt_options, dict):
                raise BusinessException(
                    message=("optimize_prompt_options必须是对象"),
                    status_code=400,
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
                    message=("tools必须是非空对象列表"),
                    status_code=400,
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
    def _build_prompt(
        request: ImageGenerateRequest,
    ) -> str:
        """
        构造最终图片提示词。

        火山方舟没有独立negative_prompt和ratio字段，
        因此将其转换为自然语言约束。
        """
        prompt_parts = [request.prompt]

        if request.negative_prompt:
            prompt_parts.append(f"需要避免的内容：{request.negative_prompt}")

        # 明确像素尺寸已经决定宽高比，
        # 不再重复添加ratio约束。
        has_exact_pixel_size = request.size is not None and "x" in request.size.lower()

        if request.ratio and not has_exact_pixel_size:
            prompt_parts.append(f"画面宽高比要求：{request.ratio}")

        return "\n".join(prompt_parts)

    @classmethod
    def _validate_request(
        cls,
        request: ImageGenerateRequest,
    ) -> dict[str, Any]:
        """
        校验Seedream 5.0 Lite请求。
        """
        provider_options = cls._get_provider_options(request)

        if request.quality is not None:
            raise BusinessException(
                message=("火山方舟Seedream 5.0 Lite当前不支持通用quality参数"),
                status_code=400,
            )

        if request.seed is not None and request.seed < 0:
            raise BusinessException(
                message=("火山方舟Seedream 5.0 Lite的seed不能小于0"),
                status_code=400,
            )

        if request.guidance_scale is not None:
            raise BusinessException(
                message=("火山方舟Seedream 5.0 Lite不支持guidance_scale参数"),
                status_code=400,
            )

        return provider_options

    @classmethod
    def build_params(
        cls,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        """
        构造官方图片生成请求参数。
        """
        provider_options = cls._validate_request(request)

        params: dict[str, Any] = {
            "model": context.model_id,
            "prompt": cls._build_prompt(request),
            "response_format": "url",
            "output_format": (request.output_format),
            "watermark": request.watermark,
            "stream": False,
            "sequential_image_generation": (
                "auto" if request.max_images > 1 else "disabled"
            ),
        }

        if request.images:
            params["image"] = (
                request.images[0] if len(request.images) == 1 else request.images
            )

        if request.size is not None:
            # Ark支持小写2k/3k/4k，
            # 或明确的WIDTHxHEIGHT尺寸。
            params["size"] = request.size.strip()

        if request.seed is not None:
            params["seed"] = request.seed

        if request.max_images > 1:
            params["sequential_image_generation_options"] = {
                "max_images": request.max_images,
            }

        optimize_prompt_options = provider_options.get("optimize_prompt_options")

        if optimize_prompt_options is not None:
            params["optimize_prompt_options"] = optimize_prompt_options

        tools = provider_options.get("tools")

        if tools is not None:
            params["tools"] = tools

        return params
