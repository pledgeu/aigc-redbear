from typing import Any

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsMuseImageT2I:
    """WaveSpeed Meta Muse Image; fixed output size, one image per run."""

    model_code = "muse-image-text-to-image"
    EDIT = False
    RATIOS = {"21:9", "16:9", "4:3", "3:2", "1:1", "2:3", "3:4", "9:16", "9:21"}

    @classmethod
    def build_params(cls, request: ImageGenerateRequest, context: ProviderContext) -> dict[str, Any]:
        if cls.EDIT:
            if not request.images or len(request.images) > 10:
                raise BusinessException("Muse Image编辑需要1至10张参考图片", 400)
        elif request.images:
            raise BusinessException("Muse Image文生图不接受参考图片", 400)
        if request.ratio is not None and request.ratio not in cls.RATIOS:
            raise BusinessException(f"Muse Image不支持比例{request.ratio}", 400)
        for field in ("size", "quality", "negative_prompt", "seed", "guidance_scale"):
            if getattr(request, field) is not None:
                raise BusinessException(f"Muse Image不支持{field}参数", 400)
        if request.watermark or request.max_images != 1 or request.provider_options:
            raise BusinessException("Muse Image仅支持单张输出，不支持水印或额外Provider参数", 400)
        if request.output_format not in {"png", "jpeg", "webp"}:
            raise BusinessException("Muse Image仅支持png、jpeg或webp格式", 400)
        params = {"prompt": request.prompt, "output_format": request.output_format}
        if request.ratio is not None:
            params["aspect_ratio"] = request.ratio
        if cls.EDIT:
            params["image_urls"] = request.images
        return params


class WsMuseImageEdit(WsMuseImageT2I):
    model_code = "muse-image-image-edit"
    EDIT = True
