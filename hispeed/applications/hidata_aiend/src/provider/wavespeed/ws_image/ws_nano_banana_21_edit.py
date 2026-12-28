from typing import Any

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsNanoBanana21Edit:
    """WaveSpeed Nano Banana 2.1 图片编辑模型。"""

    model_code = "nano-banana-2-1-image-edit"
    RATIOS = {
        "1:1",
        "3:2",
        "2:3",
        "3:4",
        "4:3",
        "4:5",
        "5:4",
        "9:16",
        "16:9",
        "21:9",
        "1:4",
        "4:1",
        "1:8",
        "8:1",
    }
    RESOLUTIONS = {"1k", "2k", "4k"}
    OPTION_KEYS = {"enable_web_search", "enable_image_search"}
    MAX_IMAGES = 14

    @classmethod
    def build_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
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
        for field in cls.OPTION_KEYS:
            if options.get(field) is not None:
                params[field] = options[field]
        return params

    @classmethod
    def _validate_request(cls, request: ImageGenerateRequest) -> dict[str, Any]:
        cls._validate_common(request)
        if not request.images:
            raise BusinessException(
                "Nano Banana 2.1图片编辑模型必须提供至少一张参考图片", 400
            )
        if len(request.images) > cls.MAX_IMAGES:
            raise BusinessException(
                f"Nano Banana 2.1图片编辑模型最多支持{cls.MAX_IMAGES}张参考图片", 400
            )
        if request.ratio is not None and request.ratio not in cls.RATIOS:
            raise BusinessException(f"Nano Banana 2.1不支持比例{request.ratio}", 400)
        if request.size is not None and request.size not in cls.RESOLUTIONS:
            raise BusinessException(f"Nano Banana 2.1不支持分辨率{request.size}", 400)
        if request.quality is not None:
            raise BusinessException("Nano Banana 2.1不支持quality参数", 400)
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.OPTION_KEYS
        if unsupported:
            raise BusinessException(
                f"Nano Banana 2.1不支持以下Provider参数：{', '.join(sorted(unsupported))}",
                400,
            )
        for field in cls.OPTION_KEYS:
            value = options.get(field)
            if value is not None and not isinstance(value, bool):
                raise BusinessException(f"{field}必须是布尔值", 400)
        return options

    @staticmethod
    def _validate_common(request: ImageGenerateRequest) -> None:
        if request.negative_prompt is not None:
            raise BusinessException("Nano Banana 2.1不支持negative_prompt", 400)
        if request.seed is not None:
            raise BusinessException("Nano Banana 2.1不支持seed", 400)
        if request.guidance_scale is not None:
            raise BusinessException("Nano Banana 2.1不支持guidance_scale", 400)
        if request.watermark:
            raise BusinessException("Nano Banana 2.1不支持watermark", 400)
        if request.max_images != 1:
            raise BusinessException("Nano Banana 2.1单次只能输出一张图片", 400)
        if request.output_format not in {"png", "jpeg"}:
            raise BusinessException("Nano Banana 2.1仅支持png或jpeg格式", 400)
