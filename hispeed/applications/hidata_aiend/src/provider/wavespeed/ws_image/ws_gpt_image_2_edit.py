from typing import Any

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsGptImage2Edit:
    """WaveSpeed GPT Image 2 图片编辑模型。"""

    model_code = "gpt-image-2-image-edit"
    RATIOS = {"1:1", "3:2", "2:3", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"}
    RESOLUTIONS = {"1k", "2k", "4k"}
    QUALITIES = {"low", "medium", "high"}
    MAX_IMAGES = 16

    @classmethod
    def build_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        cls._validate_common(request)
        if not request.images:
            raise BusinessException(
                "GPT Image 2图片编辑模型必须提供至少一张参考图片", 400
            )
        if len(request.images) > cls.MAX_IMAGES:
            raise BusinessException(
                f"GPT Image 2图片编辑模型最多支持{cls.MAX_IMAGES}张参考图片", 400
            )
        if request.ratio is not None and request.ratio not in cls.RATIOS:
            raise BusinessException(f"GPT Image 2不支持比例{request.ratio}", 400)
        if request.size is not None and request.size not in cls.RESOLUTIONS:
            raise BusinessException(f"GPT Image 2不支持分辨率{request.size}", 400)
        if request.quality is not None and request.quality not in cls.QUALITIES:
            raise BusinessException(f"GPT Image 2不支持质量级别{request.quality}", 400)
        params: dict[str, Any] = {
            "prompt": request.prompt,
            "images": request.images,
            "output_format": request.output_format,
            "enable_base64_output": False,
        }
        if request.ratio is not None:
            params["aspect_ratio"] = request.ratio
        if request.size is not None:
            params["resolution"] = request.size
        if request.quality is not None:
            params["quality"] = request.quality
        return params

    @staticmethod
    def _validate_common(request: ImageGenerateRequest) -> None:
        if request.negative_prompt is not None:
            raise BusinessException("GPT Image 2不支持negative_prompt", 400)
        if request.seed is not None:
            raise BusinessException("GPT Image 2不支持seed", 400)
        if request.guidance_scale is not None:
            raise BusinessException("GPT Image 2不支持guidance_scale", 400)
        if request.watermark:
            raise BusinessException("GPT Image 2不支持watermark", 400)
        if request.max_images != 1:
            raise BusinessException("GPT Image 2单次只能输出一张图片", 400)
        if request.output_format not in {"png", "jpeg"}:
            raise BusinessException("GPT Image 2仅支持png或jpeg格式", 400)
        if request.provider_options:
            fields = ", ".join(sorted(request.provider_options))
            raise BusinessException(f"GPT Image 2不支持以下Provider参数：{fields}", 400)
