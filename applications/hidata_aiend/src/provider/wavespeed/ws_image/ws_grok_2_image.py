from typing import Any

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsGrok2Image:
    """WaveSpeed Grok 2 Image 文生图模型。"""

    model_code = "grok-2-image"

    @classmethod
    def build_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        if request.images:
            raise BusinessException("Grok 2 Image不接受参考图片", 400)
        if request.negative_prompt is not None:
            raise BusinessException("Grok 2 Image不支持negative_prompt", 400)
        if request.seed is not None:
            raise BusinessException("Grok 2 Image不支持seed", 400)
        if request.guidance_scale is not None:
            raise BusinessException("Grok 2 Image不支持guidance_scale", 400)
        if request.watermark:
            raise BusinessException("Grok 2 Image不支持watermark", 400)
        if request.max_images != 1:
            raise BusinessException("Grok 2 Image单次只能生成一张图片", 400)
        if request.output_format not in {"png", "jpeg"}:
            raise BusinessException("Grok 2 Image仅支持png或jpeg格式", 400)
        if request.ratio is not None:
            raise BusinessException("Grok 2 Image不支持ratio参数", 400)
        if request.size is not None:
            raise BusinessException("Grok 2 Image不支持resolution参数", 400)
        if request.quality is not None:
            raise BusinessException("Grok 2 Image不支持quality参数", 400)
        if request.provider_options:
            fields = ", ".join(sorted(request.provider_options))
            raise BusinessException(
                f"Grok 2 Image不支持以下Provider参数：{fields}", 400
            )
        return {"prompt": request.prompt, "num_images": 1}
