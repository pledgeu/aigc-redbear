"""Seedream 5.5 image generation, reference fusion and transparent editing."""

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_0_lite import HsfzSeedream50Lite
from applications.hidata_aiend.src.utils.exception import BusinessException


class HsfzSeedream55:
    model_code = "doubao-seedream-5-5"

    @classmethod
    def build_params(cls, request, context):
        if request.max_images != 1 or len(request.images) > 10:
            raise BusinessException("Seedream 5.5仅支持单图输出和最多10张参考图", 400)
        if any(getattr(request, key) is not None for key in ("quality", "seed", "guidance_scale")):
            raise BusinessException("Seedream 5.5不支持quality、seed或guidance_scale", 400)
        # Tier-only sizes keep quotes aligned with the provider's pixel bands.
        size = (request.size or "2k").lower()
        if size not in {"1k", "1.5k", "2k"}:
            raise BusinessException("Seedream 5.5请选择1K、1.5K或2K输出", 400)
        if request.output_format not in {"png", "jpeg"}:
            raise BusinessException("Seedream 5.5仅支持PNG或JPEG", 400)
        options = dict(request.provider_options or {})
        if set(options) - {"background", "optimize_prompt_options"}:
            raise BusinessException("Seedream 5.5不支持该Provider参数", 400)
        background = options.get("background", "auto")
        if background not in ("auto", "opaque", "transparent"):
            raise BusinessException("background必须为auto、opaque或transparent", 400)
        if background == "transparent" and request.output_format != "png":
            raise BusinessException("透明背景需要PNG输出", 400)
        optimize = options.get("optimize_prompt_options")
        if optimize is not None and optimize != {"mode": "standard"}:
            raise BusinessException("Seedream 5.5仅支持standard提示词优化", 400)
        params = {
            "model": context.model_id,
            "prompt": HsfzSeedream50Lite._build_prompt(request),
            "size": size.upper(),
            "response_format": "url",
            "output_format": request.output_format,
            "watermark": request.watermark,
            "stream": False,
            # Works with the deployed Ark SDK without requiring an upgrade.
            "extra_body": {"background": background},
        }
        if request.images:
            params["image"] = request.images[0] if len(request.images) == 1 else request.images
        # Standard optimization is the provider default; older SDKs need no nested option.
        return params
