from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class KlImage30:
    """可灵 Image 3.0 官方图片生成请求构造器。"""

    model_code = "kling-image-3-0"
    SUPPORTED_RATIOS = {
        "16:9",
        "9:16",
        "1:1",
        "4:3",
        "3:4",
        "3:2",
        "2:3",
        "21:9",
    }
    PROVIDER_OPTION_KEYS = {
        "callback_url",
        "external_task_id",
        "element_list",
    }

    @classmethod
    def _get_provider_options(
        cls,
        request: ImageGenerateRequest,
    ) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            raise BusinessException(
                "Kling Image 3.0不支持以下Provider参数："
                + ", ".join(sorted(unsupported)),
                400,
            )

        callback_url = options.get("callback_url")
        if callback_url is not None:
            parsed_url = (
                urlparse(callback_url) if isinstance(callback_url, str) else None
            )
            if (
                parsed_url is None
                or parsed_url.scheme not in {"http", "https"}
                or not parsed_url.netloc
            ):
                raise BusinessException(
                    "callback_url必须是有效的HTTP或HTTPS地址",
                    400,
                )
            options["callback_url"] = callback_url.strip()

        external_task_id = options.get("external_task_id")
        if external_task_id is not None:
            if (
                not isinstance(external_task_id, str)
                or not external_task_id.strip()
                or len(external_task_id.strip()) > 200
            ):
                raise BusinessException(
                    "external_task_id必须是长度不超过200的非空字符串",
                    400,
                )
            options["external_task_id"] = external_task_id.strip()

        element_list = options.get("element_list")
        if element_list is not None:
            if not isinstance(element_list, list) or not element_list:
                raise BusinessException("element_list必须是非空对象列表", 400)
            if not all(
                isinstance(item, dict)
                and set(item) == {"element_id"}
                and isinstance(item["element_id"], int)
                and not isinstance(item["element_id"], bool)
                and item["element_id"] > 0
                for item in element_list
            ):
                raise BusinessException(
                    "element_list每项必须仅包含正整数element_id",
                    400,
                )

        return options

    @classmethod
    def build_params(
        cls,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._get_provider_options(request)

        if len(request.prompt) > 2500:
            raise BusinessException("Kling Image 3.0提示词不能超过2500个字符", 400)
        if len(request.images) > 1:
            raise BusinessException("Kling Image 3.0最多接受一张参考图", 400)
        if request.images and request.negative_prompt:
            raise BusinessException("Kling Image 3.0图生图不支持negative_prompt", 400)
        if request.negative_prompt and len(request.negative_prompt) > 2500:
            raise BusinessException("negative_prompt不能超过2500个字符", 400)
        if request.seed is not None or request.guidance_scale is not None:
            raise BusinessException("Kling Image 3.0不支持seed或guidance_scale", 400)
        if request.quality is not None:
            raise BusinessException("Kling Image 3.0不支持quality参数", 400)
        if request.output_format != "png":
            raise BusinessException("Kling Image 3.0不支持指定非PNG输出格式", 400)
        if request.max_images > 9:
            raise BusinessException("Kling Image 3.0单次最多生成9张图片", 400)

        element_list = options.get("element_list") or []
        if len(request.images) + len(element_list) > 10:
            raise BusinessException("参考图片和参考主体数量之和不能超过10", 400)

        ratio = request.ratio or "16:9"
        if ratio not in cls.SUPPORTED_RATIOS:
            raise BusinessException(f"Kling Image 3.0不支持比例{ratio}", 400)

        size = (request.size or "2k").lower()
        if size not in {"1k", "2k"}:
            raise BusinessException("Kling Image 3.0仅支持1k或2k", 400)

        payload: dict[str, Any] = {
            "model_name": context.model_id,
            "prompt": request.prompt,
            "resolution": size,
            "n": request.max_images,
            "aspect_ratio": ratio,
            "watermark_info": {"enabled": bool(request.watermark)},
        }
        if request.negative_prompt:
            payload["negative_prompt"] = request.negative_prompt
        if request.images:
            payload["image"] = request.images[0]
        for field_name in cls.PROVIDER_OPTION_KEYS:
            value = options.get(field_name)
            if value is not None:
                payload[field_name] = value
        return payload
