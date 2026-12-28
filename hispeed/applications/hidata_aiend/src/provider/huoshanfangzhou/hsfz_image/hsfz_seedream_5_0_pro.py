"""Source Seedream Pro capability, adapted to the target's provider context."""

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_0_lite import (
    HsfzSeedream50Lite,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class HsfzSeedream50Pro:
    model_code = "doubao-seedream-5-0-pro"

    @classmethod
    def build_params(cls, request, context):
        if request.max_images != 1 or len(request.images) > 10:
            raise BusinessException("Seedream Pro仅支持单图输出和最多10张参考图", 400)
        if any(
            getattr(request, name) is not None
            for name in ("quality", "seed", "guidance_scale")
        ):
            raise BusinessException(
                "Seedream Pro不支持quality、seed或guidance_scale", 400
            )
        if request.size is not None and request.size.lower() not in {"2k", "4k"}:
            raise BusinessException("Seedream Pro仅支持2K或4K输出", 400)
        options = dict(request.provider_options or {})
        if set(options) - {"optimize_prompt_options"}:
            raise BusinessException("Seedream Pro不支持该Provider参数", 400)
        optimize = options.get("optimize_prompt_options")
        if optimize is not None:
            if (
                not isinstance(optimize, dict)
                or set(optimize) - {"mode"}
                or optimize.get("mode") not in {"standard", "fast"}
            ):
                raise BusinessException(
                    "optimize_prompt_options.mode必须为standard或fast", 400
                )
        params = {
            "model": context.model_id,
            "prompt": HsfzSeedream50Lite._build_prompt(request),
            "response_format": "url",
            "output_format": request.output_format,
            "watermark": request.watermark,
            "stream": False,
        }
        if request.images:
            params["image"] = (
                request.images[0] if len(request.images) == 1 else request.images
            )
        if request.size:
            params["size"] = request.size.upper()
        if optimize is not None:
            params["optimize_prompt_options"] = optimize
        return params
