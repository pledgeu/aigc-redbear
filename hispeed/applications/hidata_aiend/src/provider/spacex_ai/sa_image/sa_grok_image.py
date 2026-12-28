from __future__ import annotations

from typing import Any

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class SaGrokImage:
    """xAI Grok Imagine image request builder."""

    model_code = "grok-image"
    SUPPORTED_RATIOS = {
        "1:1",
        "16:9",
        "9:16",
        "4:3",
        "3:4",
        "3:2",
        "2:3",
        "2:1",
        "1:2",
        "19.5:9",
        "9:19.5",
        "20:9",
        "9:20",
        "adaptive",
        "auto",
    }

    @classmethod
    def build_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> tuple[str, dict[str, Any]]:
        if len(request.images) > 3:
            raise BusinessException("xAI图片编辑最多接受三张参考图", 400)
        if request.negative_prompt is not None:
            raise BusinessException("xAI图片模型不支持negative_prompt", 400)
        if request.seed is not None:
            raise BusinessException("xAI图片模型不支持seed", 400)
        if request.guidance_scale is not None:
            raise BusinessException("xAI图片模型不支持guidance_scale", 400)
        if request.watermark:
            raise BusinessException("xAI图片模型不支持watermark", 400)
        if request.quality is not None:
            raise BusinessException("请通过模型代码选择xAI图片质量，不要传quality", 400)
        if request.provider_options:
            fields = ", ".join(sorted(request.provider_options))
            raise BusinessException(f"xAI图片模型不支持以下provider参数：{fields}", 400)

        payload: dict[str, Any] = {
            "model": context.model_id,
            "prompt": request.prompt,
            "response_format": "url",
            "n": request.max_images,
        }
        if request.ratio is not None:
            ratio = request.ratio.lower()
            if ratio == "21:9":
                ratio = "2:1"
            if ratio not in cls.SUPPORTED_RATIOS:
                raise BusinessException(f"xAI图片模型不支持比例{request.ratio}", 400)
            payload["aspect_ratio"] = "auto" if ratio == "adaptive" else ratio
        if request.size is not None:
            size = request.size.lower()
            if size not in {"1k", "2k"}:
                raise BusinessException("xAI图片模型仅支持1k或2k", 400)
            payload["resolution"] = size

        if not request.images:
            return "/images/generations", payload
        if len(request.images) == 1:
            payload["image"] = {
                "type": "image_url",
                "url": request.images[0],
            }
        else:
            payload["images"] = [
                {"type": "image_url", "url": url} for url in request.images
            ]
        return "/images/edits", payload
