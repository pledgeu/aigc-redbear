from typing import Any

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsNanoBananaT2I:
    """WaveSpeed Nano Banana 文生图模型。"""

    model_code = "nano-banana-text-to-image"
    RATIOS = {"1:1", "3:2", "2:3", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"}

    @classmethod
    def build_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        cls._validate_common(request)
        if request.images:
            raise BusinessException("Nano Banana文生图模型不接受参考图片", 400)
        if request.ratio is not None and request.ratio not in cls.RATIOS:
            raise BusinessException(f"Nano Banana不支持比例{request.ratio}", 400)
        if request.size is not None:
            raise BusinessException("Nano Banana不支持设置resolution", 400)
        if request.quality is not None:
            raise BusinessException("Nano Banana不支持quality参数", 400)
        params: dict[str, Any] = {
            "prompt": request.prompt,
            "output_format": request.output_format,
            "enable_base64_output": False,
        }
        if request.ratio is not None:
            params["aspect_ratio"] = request.ratio
        return params

    @staticmethod
    def _validate_common(request: ImageGenerateRequest) -> None:
        if request.negative_prompt is not None:
            raise BusinessException("Nano Banana不支持negative_prompt", 400)
        if request.seed is not None:
            raise BusinessException("Nano Banana不支持seed", 400)
        if request.guidance_scale is not None:
            raise BusinessException("Nano Banana不支持guidance_scale", 400)
        if request.watermark:
            raise BusinessException("Nano Banana不支持watermark", 400)
        if request.max_images != 1:
            raise BusinessException("Nano Banana单次只能输出一张图片", 400)
        if request.output_format not in {"png", "jpeg"}:
            raise BusinessException("Nano Banana仅支持png或jpeg格式", 400)
        if request.provider_options:
            fields = ", ".join(sorted(request.provider_options))
            raise BusinessException(f"Nano Banana不支持以下Provider参数：{fields}", 400)
